"""AI date planning: ideas, provider-verified venues, and the invitation flow.

Hard rules enforced here:
- Venue facts (name, address, rating, price level) come only from the Places
  provider response — never from the LLM or invented text.
- User locations stay coarse (city/country labels); exact coordinates are
  never read into prompts, stored on plans, or returned to clients.
- A DatePlan only becomes ``confirmed`` after the invitee accepts *and* a
  participant confirms — both people must consent.
"""
from __future__ import annotations

import logging
from datetime import datetime

from django.db.models import Q
from django.utils import timezone
from rest_framework.exceptions import NotFound, ValidationError

from apps.ai.models import (
    AIConfig,
    DateFeedback,
    DatePlan,
    DatePlanStatus,
    DateSuggestion,
    DateSuggestionKind,
    DateSuggestionStatus,
)
from apps.ai.providers.configured_provider import generate_json
from apps.ai.services import safety
from apps.ai.services.compatibility import gather_evidence
from apps.matchmaking.models import Match, MatchStatus
from integrations import places

logger = logging.getLogger(__name__)

MAX_IDEAS = 5

IDEAS_SYSTEM = f"""You plan first dates for two matched members of a dating app.
{safety.SAFETY_RULES}
Rules:
- Base ideas ONLY on the shared evidence provided (shared interests,
  relationship intentions, lifestyle signals). Never invent facts about either
  person or promise venues exist.
- Suggest 3-5 concrete, realistic date ideas across budgets and energy levels.
- For each idea give a short "venue_query" — a generic places-search phrase
  like "cosy coffee shop" or "live music bar" — NOT a specific business name.
- Prefer public, safe, accessible first-date venues.
- Reply with ONLY JSON: {{"ideas": [{{"title": str, "description": str,
  "venue_query": str, "budget": "low"|"medium"|"high"}}]}}."""


def _require_feature(config: AIConfig, flag: str):
    if not getattr(config, flag, True):
        raise ValidationError({"detail": "This AI feature is currently disabled."})


def get_match_for(user, match_id) -> Match:
    match = (
        Match.objects.filter(id=match_id, status=MatchStatus.ACTIVE)
        .filter(
            Q(user_a=user) | Q(user_b=user)
        )
        .select_related("user_a__profile", "user_b__profile")
        .first()
    )
    if match is None:
        raise NotFound("Match not found.")
    return match


def _other(match: Match, user):
    return match.user_b if match.user_a_id == user.id else match.user_a


def _shared_area(match: Match) -> str:
    """Coarse shared locality label (city/country only — never coordinates)."""
    pa = getattr(match.user_a, "profile", None)
    pb = getattr(match.user_b, "profile", None)
    if not pa or not pb:
        return ""
    city_a, city_b = (pa.city or "").strip(), (pb.city or "").strip()
    country_a, country_b = (pa.country or "").strip(), (pb.country or "").strip()
    if city_a and city_a.lower() == city_b.lower():
        return ", ".join(part for part in (city_a, country_a or country_b) if part)
    if country_a and country_a.lower() == country_b.lower():
        return country_a
    return ""


def _idea_evidence(match: Match) -> list[str]:
    return gather_evidence(match.user_a, match.user_b)


def _validate_ideas(payload) -> dict:
    if not isinstance(payload, dict) or not isinstance(payload.get("ideas"), list):
        raise ValueError("ideas payload must contain an ideas list")
    ideas = []
    for item in payload["ideas"][:MAX_IDEAS]:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()[:160]
        if not title:
            continue
        budget = str(item.get("budget") or "medium").lower()
        ideas.append({
            "title": title,
            "description": str(item.get("description") or "").strip()[:500],
            "venue_query": str(item.get("venue_query") or "").strip()[:120],
            "budget": budget if budget in ("low", "medium", "high") else "medium",
        })
    if not ideas:
        raise ValueError("no usable ideas returned")
    return {"ideas": ideas}


def suggest(user, match_id) -> dict:
    """Generate date ideas for a match; attach provider venues when possible."""
    config = AIConfig.get()
    _require_feature(config, "date_planning_enabled")
    match = get_match_for(user, match_id)

    evidence = _idea_evidence(match)
    evidence_text = "\n".join(f"- {e}" for e in evidence) if evidence else "- No shared profile signals yet"

    parsed, result = generate_json(
        [
            {"role": "system", "content": IDEAS_SYSTEM},
            {"role": "user", "content": f"Shared evidence:\n{evidence_text}\n\nPropose first-date ideas."},
        ],
        validate=_validate_ideas,
        max_tokens=900,
        feature="date_planning",
        user=user,
    )

    area = _shared_area(match)
    suggestions = []
    for idea in parsed["ideas"]:
        rec = DateSuggestion.objects.create(
            match=match,
            created_by=user,
            kind=DateSuggestionKind.IDEA,
            title=idea["title"],
            description=idea["description"],
            venue=None,
        )
        suggestions.append(_serialize_suggestion(rec))

    venue_note = None
    venues = []
    if places.is_configured() and area:
        # Search venues for the first idea's generic query in the shared area.
        query = parsed["ideas"][0]["venue_query"] or parsed["ideas"][0]["title"]
        try:
            found = places.search_places(f"{query} in {area}", max_results=6)
        except places.PlacesUnavailable:
            found = []
            venue_note = "Venue search is temporarily unavailable — the ideas above still stand on their own."
        for venue in found:
            rec = DateSuggestion.objects.create(
                match=match,
                created_by=user,
                kind=DateSuggestionKind.VENUE,
                title=venue["name"],
                description=f"{venue['address']} · rating {venue['rating'] or 'n/a'}",
                venue=venue,
            )
            venues.append(_serialize_suggestion(rec))
    elif not places.is_configured():
        venue_note = "Live venue search isn't configured — suggestions are date ideas, not bookable venues."
    elif not area:
        venue_note = "You and your match appear to be in different locations — here are ideas you can adapt anywhere."

    return {
        "suggestions": suggestions + venues,
        "venue_note": venue_note,
        "shared_area": area or None,
        "provider": {"provider": result.get("provider", ""), "model": result.get("model", "")},
    }


def search_venues(user, match_id, query: str) -> dict:
    """Direct Places text search scoped to the match's shared area."""
    config = AIConfig.get()
    _require_feature(config, "date_planning_enabled")
    match = get_match_for(user, match_id)
    if not places.is_configured():
        raise ValidationError({"detail": "Venue search is not configured."})
    area = _shared_area(match)
    if not area:
        raise ValidationError({"detail": "No shared location — try date ideas instead."})
    try:
        found = places.search_places(f"{query} in {area}", max_results=8)
    except places.PlacesUnavailable:
        raise
    results = []
    for venue in found:
        rec = DateSuggestion.objects.create(
            match=match, created_by=user,
            kind=DateSuggestionKind.VENUE, title=venue["name"],
            description=f"{venue['address']} · rating {venue['rating'] or 'n/a'}",
            venue=venue,
        )
        results.append(_serialize_suggestion(rec))
    return {"venues": results, "shared_area": area}


def _serialize_suggestion(rec: DateSuggestion) -> dict:
    return {
        "id": str(rec.id),
        "kind": rec.kind,
        "title": rec.title,
        "description": rec.description,
        "venue": rec.venue,
        "status": rec.status,
        "created_at": rec.created_at.isoformat(),
    }


def _serialize_plan(plan: DatePlan, viewer) -> dict:
    return {
        "id": str(plan.id),
        "match_id": str(plan.match_id),
        "title": plan.title,
        "description": plan.description,
        "venue": plan.venue,
        "location_label": plan.location_label,
        "scheduled_for": plan.scheduled_for.isoformat() if plan.scheduled_for else None,
        "status": plan.status,
        "created_by_me": plan.created_by_id == viewer.id,
        "other_user_id": str(plan.other_user(viewer).id),
        "created_at": plan.created_at.isoformat(),
        "responded_at": plan.responded_at.isoformat() if plan.responded_at else None,
        "confirmed_at": plan.confirmed_at.isoformat() if plan.confirmed_at else None,
    }


def list_plans(user, match_id=None) -> dict:
    qs = DatePlan.objects.filter(
        Q(match__user_a=user) | Q(match__user_b=user)
    ).select_related("match__user_a__profile", "match__user_b__profile").order_by("-created_at")
    if match_id:
        qs = qs.filter(match_id=match_id)
    return {"plans": [_serialize_plan(p, user) for p in qs[:50]]}


def create_plan(user, match_id, data: dict) -> dict:
    config = AIConfig.get()
    _require_feature(config, "date_planning_enabled")
    match = get_match_for(user, match_id)

    title = str(data.get("title") or "").strip()[:160]
    venue = data.get("venue")
    suggestion_id = data.get("suggestion_id")

    if suggestion_id:
        suggestion = DateSuggestion.objects.filter(
            id=suggestion_id, match=match, status=DateSuggestionStatus.OPEN
        ).first()
        if suggestion is None:
            raise ValidationError({"suggestion_id": "Suggestion not found."})
        if not title:
            title = suggestion.title
        if venue is None:
            venue = suggestion.venue
        suggestion.status = DateSuggestionStatus.CHOSEN
        suggestion.save(update_fields=["status", "updated_at"])
    if not title:
        raise ValidationError({"title": "A date needs a title or a suggestion."})

    scheduled_for = None
    raw_when = data.get("scheduled_for")
    if raw_when:
        if isinstance(raw_when, datetime):
            scheduled_for = raw_when
            if timezone.is_naive(scheduled_for):
                scheduled_for = timezone.make_aware(scheduled_for)
        else:
            try:
                scheduled_for = datetime.fromisoformat(str(raw_when).replace("Z", "+00:00"))
                if timezone.is_naive(scheduled_for):
                    scheduled_for = timezone.make_aware(scheduled_for)
            except ValueError:
                raise ValidationError({"scheduled_for": "Invalid datetime."})

    venue_data = venue if isinstance(venue, dict) and venue.get("name") else None
    location_label = str(data.get("location_label") or "")[:160]
    if not location_label and venue_data:
        location_label = venue_data.get("address", "")[:160]

    plan = DatePlan.objects.create(
        match=match,
        created_by=user,
        title=title,
        description=str(data.get("description") or "")[:1000],
        venue=venue_data,
        location_label=location_label,
        scheduled_for=scheduled_for,
        status=DatePlanStatus.PROPOSED,
    )
    return {"plan": _serialize_plan(plan, user)}


def _get_plan_for(user, plan_id) -> DatePlan:
    plan = (
        DatePlan.objects.filter(id=plan_id)
        .filter(
            Q(match__user_a=user) | Q(match__user_b=user)
        )
        .select_related("match__user_a", "match__user_b")
        .first()
    )
    if plan is None:
        raise NotFound("Date plan not found.")
    return plan


def respond(user, plan_id, action: str) -> dict:
    plan = _get_plan_for(user, plan_id)
    if user.id == plan.created_by_id:
        raise ValidationError({"detail": "The person who proposed the date can't respond to their own invitation."})
    if action == "accept":
        if plan.status != DatePlanStatus.PROPOSED:
            raise ValidationError({"detail": "This date is no longer open for responses."})
        plan.status = DatePlanStatus.ACCEPTED
    elif action == "decline":
        if plan.status not in (DatePlanStatus.PROPOSED, DatePlanStatus.ACCEPTED):
            raise ValidationError({"detail": "This date can no longer be declined."})
        plan.status = DatePlanStatus.DECLINED
    else:
        raise ValidationError({"action": "Must be 'accept' or 'decline'."})
    plan.responded_at = timezone.now()
    plan.save(update_fields=["status", "responded_at", "updated_at"])
    return {"plan": _serialize_plan(plan, user)}


def confirm(user, plan_id) -> dict:
    """Mark confirmed — requires prior acceptance by the invitee."""
    plan = _get_plan_for(user, plan_id)
    if plan.status != DatePlanStatus.ACCEPTED:
        raise ValidationError({"detail": "The date must be accepted before it can be confirmed."})
    plan.status = DatePlanStatus.CONFIRMED
    plan.confirmed_at = timezone.now()
    plan.save(update_fields=["status", "confirmed_at", "updated_at"])
    return {"plan": _serialize_plan(plan, user)}


def cancel(user, plan_id) -> dict:
    plan = _get_plan_for(user, plan_id)
    if plan.status in (DatePlanStatus.CONFIRMED, DatePlanStatus.DECLINED, DatePlanStatus.CANCELLED):
        raise ValidationError({"detail": "This date can no longer be cancelled."})
    plan.status = DatePlanStatus.CANCELLED
    plan.save(update_fields=["status", "updated_at"])
    return {"plan": _serialize_plan(plan, user)}


def add_feedback(user, plan_id, rating: int, note: str = "") -> dict:
    plan = _get_plan_for(user, plan_id)
    if rating < 1 or rating > 5:
        raise ValidationError({"rating": "Rating must be between 1 and 5."})
    feedback, _ = DateFeedback.objects.update_or_create(
        plan=plan, user=user, defaults={"rating": rating, "note": note[:500]}
    )
    return {"feedback": {"id": str(feedback.id), "rating": feedback.rating}}
