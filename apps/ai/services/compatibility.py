"""Explainable compatibility: rule-based scoring plus grounded NL explanations.

Explanations may only cite evidence actually present in the two profiles —
shared interests, overlapping intentions, shared languages, coarse location,
lifestyle tags. When the provider is unavailable or returns unusable text we
fall back to a deterministic rule-based explanation so the feature never
fabricates compatibility facts.
"""
from __future__ import annotations

import logging

from apps.ai.providers.configured_provider import chat
from apps.ai.services import safety
from apps.discovery import scoring
from integrations.ai_provider import AIUnavailable

logger = logging.getLogger(__name__)

EXPLAIN_SYSTEM = f"""You explain dating-profile compatibility to the member themselves.
{safety.SAFETY_RULES}
Rules for your explanation:
- Use ONLY the evidence listed. Never invent shared interests, facts or feelings.
- Write 1-3 warm, specific sentences a matchmaker would say.
- Do not guarantee romantic success or outcomes.
- Do not mention scores, numbers or internal factors."""


def gather_evidence(viewer, candidate) -> list[str]:
    """Concrete, profile-grounded facts about the pair (mutual signals only)."""
    pv = getattr(viewer, "profile", None)
    pc = getattr(candidate, "profile", None)
    if not pv or not pc:
        return []

    evidence: list[str] = []

    a_ints = set(pv.interests.values_list("name", flat=True))
    b_ints = set(pc.interests.values_list("name", flat=True))
    shared = sorted(a_ints & b_ints)
    if shared:
        evidence.append("Shared interests: " + ", ".join(shared[:8]))

    a_lang = set(pv.languages.values_list("name", flat=True))
    b_lang = set(pc.languages.values_list("name", flat=True))
    shared_lang = sorted(a_lang & b_lang)
    if shared_lang:
        evidence.append("Shared languages: " + ", ".join(shared_lang))

    a_int = set(pv.relationship_intentions or [])
    b_int = set(pc.relationship_intentions or [])
    if a_int and b_int and (a_int & b_int):
        evidence.append("Overlapping relationship intentions")

    if pv.country_code and pc.country_code:
        if pv.country_code == pc.country_code:
            evidence.append("Both list the same country")
        else:
            evidence.append("Different countries (international pairing)")

    a_life = set((pv.lifestyle or {}).keys())
    b_life = set((pc.lifestyle or {}).keys())
    shared_life = sorted(a_life & b_life)
    if shared_life:
        evidence.append("Similar self-described lifestyle areas: " + ", ".join(shared_life[:6]))

    return evidence


def template_explanation(factors: dict) -> str:
    reasons = [f["reason"] for f in factors.values() if isinstance(f, dict) and f.get("reason")]
    if not reasons:
        return (
            "There isn't enough shared profile information yet to explain a strong "
            "compatibility — completing your profile helps the matchmaker do better."
        )
    return "You appear compatible because of " + "; ".join(reasons).lower() + "."


def explain_pair(viewer, candidate, *, feature: str = "compatibility", user=None) -> dict:
    """Return score, factor breakdown and a grounded explanation."""
    score, factors = scoring.score_pair(viewer, candidate)
    evidence = gather_evidence(viewer, candidate)

    explanation = template_explanation(factors)
    kind = "rule"
    provider = model = ""
    usage: dict = {}

    if evidence:
        prompt = "\n".join(
            [
                "Member asking about their own compatibility with another member.",
                "Evidence (the only facts you may use):",
                *[f"- {item}" for item in evidence],
                "Write the compatibility explanation now.",
            ]
        )
        try:
            result = chat(
                [
                    {"role": "system", "content": EXPLAIN_SYSTEM},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=220,
                feature=feature,
                user=user,
            )
            text = result["text"].strip()
            if text:
                explanation, kind = text, "ai"
                provider, model = result.get("provider", ""), result.get("model", "")
                usage = result.get("usage") or {}
        except AIUnavailable:
            logger.info("AI explanation unavailable; using rule-based fallback")

    return {
        "score": score,
        "factors": factors,
        "explanation": explanation,
        "explanation_kind": kind,
        "provider": provider,
        "model": model,
        "usage": usage,
    }
