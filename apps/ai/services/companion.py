"""Relationship companion: private, non-clinical guidance.

The companion answers general dating/relationship questions using only what
the user shares in the prompt plus coarse preference context. It must never
diagnose, guarantee outcomes, or act as a therapist — the system prompt and
output validation enforce the boundary, and every response carries an
explicit disclaimer.
"""
from __future__ import annotations

from rest_framework.exceptions import ValidationError

from apps.ai.models import AIConfig
from apps.ai.providers.configured_provider import generate_json
from apps.ai.services import safety

DISCLAIMER = (
    "I'm a dating companion, not a therapist. For anything serious — mental "
    "health, abuse, legal matters — please talk to a qualified professional."
)

COMPANION_SYSTEM = f"""You are a warm, balanced relationship companion inside a
dating app. Help the user with dating confidence, communication, healthy
boundaries, conflict resolution, rejection, first dates and deciding what
they want from dating.

{safety.SAFETY_RULES}
Hard boundaries:
- You are NOT a licensed therapist and must never diagnose anyone or claim
  clinical expertise.
- Never guarantee relationship outcomes, compatibility or "the one".
- Never encourage coercion, manipulation, stalking, or ignoring a "no".
- If the user describes abuse, self-harm, or a crisis, respond with empathy
  and encourage professional support.
- Keep advice practical and grounded; ask a clarifying question only when
  the answer would meaningfully change the advice.

Reply with ONLY JSON: {{"reply": str}} — 2-6 sentences of direct, kind advice."""


def _validate(payload):
    if not isinstance(payload, dict):
        raise ValueError("payload must be an object")
    reply = str(payload.get("reply") or "").strip()
    if not reply:
        raise ValueError("reply missing")
    return {"reply": reply[:2000]}


def ask(user, question: str, context: str = "") -> dict:
    config = AIConfig.get()
    if not getattr(config, "companion_enabled", True):
        raise ValidationError({"detail": "The relationship companion is currently disabled."})

    refusal = safety.screen_input(question)
    if refusal:
        raise ValidationError({"detail": safety.REFUSAL_MESSAGE})
    context = (context or "")[:1000]
    if context and safety.screen_input(context):
        context = ""

    user_content = f"User's question:\n{question}"
    if context:
        user_content += f"\n\nAdditional context the user chose to share:\n{context}"

    parsed, result = generate_json(
        [
            {"role": "system", "content": COMPANION_SYSTEM},
            {"role": "user", "content": user_content},
        ],
        validate=_validate,
        max_tokens=600,
        feature="companion",
        user=user,
    )
    return {
        "kind": "companion",
        "reply": parsed["reply"],
        "disclaimer": DISCLAIMER,
        "ai_generated": True,
        "provider": {"provider": result.get("provider", ""), "model": result.get("model", "")},
    }
