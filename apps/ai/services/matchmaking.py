"""AI-powered match discovery.

Turns a conversational request into validated structured filters, runs them
through the same eligibility pipeline as the classic discovery feed (blocks,
swipes, matches, visibility and verification rules all still apply), ranks
survivors with the configurable scoring weights, and attaches grounded
compatibility explanations.
"""
from __future__ import annotations

import logging
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db.models import Q
from django.http import QueryDict
from django.utils import timezone

from apps.accounts.models import AccountStatus
from apps.ai.models import (
    AIRecommendation,
    AIRecommendationExplanationKind,
    AIRecommendationStatus,
    AIUserSettings,
)
from apps.ai.providers.configured_provider import generate_json
from apps.ai.services import compatibility, safety
from apps.ai.services.compatibility import template_explanation
from apps.discovery import selectors, scoring
from apps.interests.models import Interest
from apps.matchmaking import services as matchmaking_services
from apps.matchmaking.models import RecommendationEvent
from apps.profiles.models import ProfileLanguage, ProfileVisibility, RelationshipIntention
from apps.profiles.serializers import PublicProfileSerializer
from integrations.ai_provider import AIUnavailable

logger = logging.getLogger(__name__)

User = get_user_model()

MAX_CANDIDATES_SCORED = 200
MAX_LIMIT = 10

QUERY_SYSTEM = f"""You convert a member's conversational dating request into structured search filters.
{safety.SAFETY_RULES}
Reply with ONLY a JSON object — no prose, no markdown — using exactly these keys:
{{
  "age_min": integer or null,
  "age_max": integer or null,
  "intentions": [one or more of: serious, casual, friendship, unsure, networking],
  "interests": [free-text interest names the member asked for],
  "languages": [ISO-ish language codes or names, e.g. "en", "Spanish"],
  "country_code": two-letter country code or null,
  "verified_only": true or false,
  "keywords": free-text terms to match headline/bio, or null,
  "mode": "nearby" or "global",
  "notes": one short sentence summarising what you understood, or null
}}
Rules:
- Only extract what the member actually asked for; use null/[] when absent.
- Never infer sensitive attributes (ethnicity, religion, health, finances).
- "nearby" means within reach of their location; "global"/"international" means worldwide."""


def _validate_query(payload) -> dict:
    if not isinstance(payload, dict):
        raise ValueError("query parse must return an object")

    def _int(value, lo, hi):
        try:
            number = int(value)
        except (TypeError, ValueError):
            return None
        return number if lo <= number <= hi else None

    age_min = _int(payload.get("age_min"), 18, 99)
    age_max = _int(payload.get("age_max"), 18, 99)
    if age_min and age_max and age_min > age_max:
        age_min, age_max = age_max, age_min

    valid_intentions = set(RelationshipIntention.values)
    intentions = [
        str(i).lower() for i in (payload.get("intentions") or [])
        if str(i).lower() in valid_intentions
    ][:5]

    interests = [str(i).strip()[:80] for i in (payload.get("interests") or []) if str(i).strip()][:10]

    languages = []
    known_codes = set(ProfileLanguage.objects.values_list("code", flat=True))
    known_names = {
        name.lower(): code
        for name, code in ProfileLanguage.objects.values_list("name", "code")
    }
    for lang in payload.get("languages") or []:
        raw = str(lang).strip()
        if not raw:
            continue
        code = raw.upper() if raw.upper() in known_codes else known_names.get(raw.lower())
        if code:
            languages.append(code)
    languages = languages[:8]

    country = str(payload.get("country_code") or "").strip().upper()
    country_code = country if len(country) == 2 and country.isalpha() else None

    mode = payload.get("mode")
    return {
        "age_min": age_min,
        "age_max": age_max,
        "intentions": intentions,
        "interests": interests,
        "languages": languages,
        "country_code": country_code,
        "verified_only": bool(payload.get("verified_only")),
        "keywords": str(payload.get("keywords") or "").strip()[:120] or None,
        "mode": "nearby" if mode == "nearby" else ("global" if mode == "global" else None),
        "notes": str(payload.get("notes") or "").strip()[:200] or None,
    }


def parse_discovery_query(user, text: str) -> tuple[dict, dict]:
    """LLM → validated filters. Returns (filters, provider_meta)."""
    parsed, result = generate_json(
        [
            {"role": "system", "content": QUERY_SYSTEM},
            {"role": "user", "content": f"Member request: {text}"},
        ],
        validate=_validate_query,
        max_tokens=500,
        feature="match_discovery",
        user=user,
    )
    meta = {"provider": result.get("provider", ""), "model": result.get("model", "")}
    return parsed, meta


def _resolve_interest_ids(names: list[str]) -> tuple[list[int], set[str]]:
    """Map free-text interest names to Interest ids. Returns (ids, matched_names)."""
    ids: list[int] = []
    matched_names: set[str] = set()
    for name in names:
        interest = (
            Interest.objects.filter(is_active=True)
            .filter(Q(name__iexact=name) | Q(slug__iexact=name.lower().replace(" ", "-")) | Q(name__icontains=name))
            .first()
        )
        if interest and interest.id not in ids:
            ids.append(interest.id)
            matched_names.add(interest.name.lower())
            matched_names.add(name.lower())
    return ids, matched_names


def _personalization_enabled(user) -> bool:
    settings_obj = AIUserSettings.objects.filter(user=user).first()
    return settings_obj is None or settings_obj.personalization_enabled


def _stored_defaults(user) -> dict:
    """ProfilePreference values used only where the query didn't specify."""
    if not _personalization_enabled(user):
        return {}
    profile = getattr(user, "profile", None)
    pref = getattr(profile, "preference", None) if profile else None
    if not pref:
        return {}
    defaults: dict = {}
    if pref.age_min or pref.age_max:
        defaults["age_min"], defaults["age_max"] = pref.age_min, pref.age_max
    if pref.relationship_intentions:
        defaults["intentions"] = list(pref.relationship_intentions)
    interest_ids = list(pref.interests.values_list("id", flat=True))
    if interest_ids:
        defaults["interest_ids"] = interest_ids
    lang_codes = list(pref.languages.values_list("code", flat=True))
    if lang_codes:
        defaults["languages"] = lang_codes
    if pref.verified_only:
        defaults["verified_only"] = True
    return defaults


def _excluded_candidate_ids(user) -> set:
    """Candidates suppressed by recent AI feedback or shown-but-unanswered recs.

    - liked / passed / dismissed within 30 days → excluded
    - shown (no feedback) within 7 days → excluded (dedup / staleness)
    """
    now = timezone.now()
    excluded: set = set()
    rows = (
        AIRecommendation.objects.filter(user=user, created_at__gte=now - timedelta(days=30))
        .values_list("candidate_id", "status", "created_at")
    )
    for candidate_id, status_value, created_at in rows:
        if status_value in (
            AIRecommendationStatus.LIKED,
            AIRecommendationStatus.PASSED,
            AIRecommendationStatus.DISMISSED,
        ):
            excluded.add(candidate_id)
        elif status_value == AIRecommendationStatus.SHOWN and created_at >= now - timedelta(days=7):
            excluded.add(candidate_id)
    return excluded


def _feedback_multipliers(user, candidate_ids: set) -> dict:
    """Measurable-feedback ranking: liked recs boost, stale negatives dampen."""
    if not candidate_ids:
        return {}
    multipliers: dict = {}
    rows = (
        AIRecommendation.objects.filter(user=user, candidate_id__in=candidate_ids)
        .values_list("candidate_id", "status")
    )
    for candidate_id, status_value in rows:
        mult = multipliers.setdefault(candidate_id, 1.0)
        if status_value == AIRecommendationStatus.LIKED:
            multipliers[candidate_id] = mult + 0.15
        elif status_value in (AIRecommendationStatus.PASSED, AIRecommendationStatus.DISMISSED):
            multipliers[candidate_id] = mult * 0.8
    return multipliers


def _to_querydict(filters: dict, interest_ids: list[int]) -> QueryDict:
    q = QueryDict(mutable=True)
    if filters.get("age_min"):
        q["age_min"] = str(filters["age_min"])
    if filters.get("age_max"):
        q["age_max"] = str(filters["age_max"])
    for intention in filters.get("intentions") or []:
        q.appendlist("intentions", intention)
    for interest_id in interest_ids:
        q.appendlist("interests", str(interest_id))
    for code in filters.get("languages") or []:
        q.appendlist("languages", code)
    if filters.get("country_code"):
        q["country"] = filters["country_code"]
    if filters.get("verified_only"):
        q["verified_only"] = "true"
    return q


def _ordered_candidates(user, mode: str | None):
    if mode == "nearby":
        ordered = selectors.nearby_candidates(user)
        if ordered is not None:
            order = {u.id: i for i, u in enumerate(ordered)}
            qs = User.objects.filter(id__in=order.keys()).select_related("profile").prefetch_related(
                "profile__interests", "profile__languages"
            )
            return sorted(qs, key=lambda u: order[u.id])
    return list(
        selectors.base_candidate_queryset(user)
        .select_related("profile")
        .prefetch_related("profile__interests", "profile__languages")
        .order_by("-profile__last_active_at")[:MAX_CANDIDATES_SCORED]
    )


def _apply_keyword_filter(candidates: list, keyword: str | None) -> list:
    if not keyword:
        return candidates
    needle = keyword.lower()
    return [
        u for u in candidates
        if needle in ((getattr(u.profile, "headline", "") or "").lower()
                      + " " + (getattr(u.profile, "bio", "") or "").lower())
    ]


def _validate_explanations(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("explanations"), dict):
        raise ValueError("explanations payload must be an object with an explanations map")
    return {
        "explanations": {
            str(k): str(v)[:500]
            for k, v in payload["explanations"].items()
        }
    }


def _batch_explanations(viewer, scored: list[dict]) -> dict[int, tuple[str, str]]:
    """One LLM call for all explanations; returns {index: (text, kind)}.

    Falls back to per-candidate rule templates on any provider/parse failure.
    """
    fallback = {
        i: (template_explanation(item["factors"]), "rule") for i, item in enumerate(scored)
    }
    if not scored:
        return {}
    try:
        lines = []
        for i, item in enumerate(scored, start=1):
            evidence = compatibility.gather_evidence(viewer, item["candidate"])
            lines.append(f"{i}. " + ("; ".join(evidence) if evidence else "No shared profile signals"))
        parsed, _result = generate_json(
            [
                {"role": "system", "content": (
                    "You write short compatibility explanations for a dating app. "
                    "Reply with ONLY JSON: {\"explanations\": {\"1\": \"...\", ...}}. "
                    "Each value is 1-2 sentences using ONLY the listed evidence. "
                    "No guarantees, no invented facts, no scores."
                )},
                {"role": "user", "content": "\n".join(lines)},
            ],
            validate=_validate_explanations,
            max_tokens=900,
            feature="match_discovery",
            user=viewer,
        )
        out: dict[int, tuple[str, str]] = {}
        for i in range(len(scored)):
            text = (parsed.get("explanations") or {}).get(str(i + 1), "").strip()
            out[i] = (text, "ai") if text else fallback[i]
        return out
    except (AIUnavailable, ValueError, TypeError) as exc:
        logger.info("Batch AI explanations unavailable (%s); using rule templates", exc)
        return fallback


def discover(user, *, query_text: str, mode: str | None = None, limit: int | None = None):
    """Full pipeline: NL → filters → eligible candidates → ranked recs."""
    limit = min(max(limit or 5, 1), MAX_LIMIT)

    filters, meta = parse_discovery_query(user, query_text)
    if mode in ("nearby", "global"):
        filters["mode"] = mode

    interest_ids, matched_interest_names = _resolve_interest_ids(filters.get("interests") or [])

    # Stored preferences fill gaps the member didn't mention — never override
    # what they explicitly asked for, and disclose what was applied.
    applied_defaults: dict = {}
    defaults = _stored_defaults(user)
    merged = dict(filters)
    for key in ("age_min", "age_max", "intentions", "languages", "country_code", "verified_only"):
        if not merged.get(key) and defaults.get(key):
            merged[key] = defaults[key]
            applied_defaults[key] = defaults[key]
    if not interest_ids and defaults.get("interest_ids"):
        interest_ids = defaults["interest_ids"]
        applied_defaults["interests"] = "saved preferences"
        matched_interest_names |= {
            n.lower() for n in Interest.objects.filter(id__in=interest_ids).values_list("name", flat=True)
        }

    candidates = _ordered_candidates(user, merged.get("mode"))
    logger.info(
        "AI discovery candidate pipeline: base=%s intentions=%s interests=%s languages=%s",
        len(candidates), merged.get("intentions") or [], interest_ids, merged.get("languages") or [],
    )

    # The eligible candidate set is deliberately bounded before applying
    # conversational filters. Apply these filters in Python over prefetched
    # profile data: JSON-array and M2M joins have differed across supported
    # database backends and were incorrectly eliminating valid candidates.
    filtered = candidates
    logger.warning("AI discovery candidates: %s", [(str(x.id), x.profile.age, x.profile.relationship_intentions, list(x.profile.interests.values_list("id", flat=True)), list(x.profile.languages.values_list("code", flat=True)), x.profile.country_code, x.email_verified_at is not None) for x in filtered])
    age_min, age_max = merged.get("age_min"), merged.get("age_max")
    if (age_min or age_max) and not (
        int(age_min or 18) <= 18 and int(age_max or 99) >= 99
    ):
        filtered = [
            candidate for candidate in filtered
            if candidate.profile.age is not None
            and candidate.profile.age >= int(age_min or 18)
            and candidate.profile.age <= int(age_max or 99)
        ]
    logger.warning("AI discovery after age filter: %s", len(filtered))

    requested_intentions = set(merged.get("intentions") or [])
    if requested_intentions:
        filtered = [
            candidate for candidate in filtered
            if requested_intentions.intersection(
                getattr(candidate.profile, "relationship_intentions", None) or []
            )
        ]
    logger.warning("AI discovery after intention filter: %s", len(filtered))

    if interest_ids:
        requested_interest_ids = set(interest_ids)
        filtered = [
            candidate for candidate in filtered
            if requested_interest_ids.intersection(
                {interest.id for interest in candidate.profile.interests.all()}
            )
        ]
    logger.warning("AI discovery after interest filter: %s", len(filtered))

    language_codes = set(merged.get("languages") or [])
    if language_codes:
        filtered = [
            candidate for candidate in filtered
            if language_codes.intersection(
                {language.code for language in candidate.profile.languages.all()}
            )
        ]
    logger.warning("AI discovery after language filter: %s", len(filtered))

    country_code = merged.get("country_code")
    if country_code:
        filtered = [
            candidate for candidate in filtered
            if candidate.profile.country_code.upper() == country_code.upper()
        ]

    if merged.get("verified_only"):
        filtered = [
            candidate for candidate in filtered
            if selectors.profile_is_verified(candidate.profile)
        ]

    logger.warning("AI discovery diagnostic: after_filters=%s intentions=%s interests=%s", len(filtered), merged.get("intentions"), interest_ids)
    filtered = _apply_keyword_filter(filtered, merged.get("keywords"))[:MAX_CANDIDATES_SCORED]

    excluded = _excluded_candidate_ids(user)
    if excluded:
        filtered = [u for u in filtered if u.id not in excluded]

    feedback_mult = _feedback_multipliers(user, {u.id for u in filtered})

    scored = []
    for candidate in filtered:
        score, factors = scoring.score_pair(user, candidate)
        score = round(score * feedback_mult.get(candidate.id, 1.0), 4)
        if score > 0:
            scored.append({"candidate": candidate, "score": score, "factors": factors})
    logger.warning("AI discovery diagnostic: scored=%s scores=%s", len(scored), [(str(item["candidate"].id), item["score"], item["factors"]) for item in scored])
    scored.sort(key=lambda item: item["score"], reverse=True)
    top = scored[:limit]

    explanations = _batch_explanations(user, top)

    matched_ids = matchmaking_services.matched_user_ids_for(user)
    liked_ids = set()

    results = []
    for index, item in enumerate(top):
        candidate = item["candidate"]
        explanation, kind = explanations.get(index, (template_explanation(item["factors"]), "rule"))
        rec = AIRecommendation.objects.create(
            user=user,
            candidate=candidate,
            rank=index,
            score=item["score"],
            factors=item["factors"],
            explanation=explanation,
            explanation_kind=(
                AIRecommendationExplanationKind.AI if kind == "ai"
                else AIRecommendationExplanationKind.RULE
            ),
            status=AIRecommendationStatus.SHOWN,
        )
        RecommendationEvent.objects.create(
            user=user, candidate=candidate, score=item["score"], factors=item["factors"],
        )
        profile = getattr(candidate, "profile", None)
        results.append({
            "recommendation_id": str(rec.id),
            "user_id": str(candidate.id),
            "profile": PublicProfileSerializer(
                profile,
                context={"request": _FakeRequest(user), "matched_ids": matched_ids, "liked_ids": liked_ids},
            ).data if profile else None,
            "compatibility": {"score": item["score"], "factors": item["factors"]},
            "explanation": explanation,
            "explanation_kind": kind,
        })

    return {
        "results": results,
        "count": len(results),
        "mode": merged.get("mode") or "global",
        "applied_defaults": applied_defaults,
        "unmatched_interests": [
            name for name in (filters.get("interests") or [])
            if name.lower() not in matched_interest_names
        ],
        "query_notes": filters.get("notes"),
        "provider": meta,
    }


class _FakeRequest:
    """Minimal request-like object for serializer context outside a view."""

    def __init__(self, user):
        self.user = user


def compatible_candidate_for(user, candidate_id):
    """Return the candidate User if a compatibility explanation is allowed."""
    try:
        candidate = User.objects.select_related("profile").prefetch_related(
            "profile__interests", "profile__languages"
        ).get(id=candidate_id)
    except User.DoesNotExist:
        return None
    if candidate.id == user.id:
        return None
    if candidate.status != AccountStatus.ACTIVE or candidate.deleted_at is not None:
        return None
    from apps.safety.models import Block

    if Block.objects.filter(blocker=user, blocked=candidate).exists() or Block.objects.filter(
        blocker=candidate, blocked=user
    ).exists():
        return None
    profile = getattr(candidate, "profile", None)
    if not profile:
        return None
    matched_ids = matchmaking_services.matched_user_ids_for(user)
    if candidate.id in matched_ids:
        return candidate
    if (
        profile.is_discoverable
        and not profile.is_incognito
        and profile.visibility == ProfileVisibility.PUBLIC
    ):
        return candidate
    return None
