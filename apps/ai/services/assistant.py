"""Assistant orchestrator: routes a member's message to the right AI service.

The model classifies intent and writes conversational replies, but every fact
it states comes from platform services — discovery selectors, scoring,
compatibility evidence and the member's own saved preferences. The model never
receives raw database access.
"""
from __future__ import annotations

import logging

from apps.ai.models import AIConversation, AIMessage, AIMessageRole
from apps.ai.providers.configured_provider import chat, generate_json
from apps.ai.services import compatibility, matchmaking, memory, safety
from integrations.ai_provider import AIUnavailable

logger = logging.getLogger(__name__)

HISTORY_LIMIT = 12
MAX_NOTES = 20

ASSISTANT_SYSTEM = f"""You are the AI Matchmaker inside a dating and social discovery app — a warm,
perceptive personal matchmaker, not a generic support bot.
{safety.SAFETY_RULES}
How you work:
- You help members find compatible people, understand compatibility, improve
  their dating profile, and communicate respectfully.
- When a member describes who they're looking for, the platform runs a real
  search over actual eligible profiles — recommend only what the tools return.
- Never claim a recommendation guarantees anything. Never fabricate users,
  matches, messages or availability.
- Keep replies concise (under ~120 words), warm and concrete.
- When you don't have a tool for something (profile editing, sending messages,
  date booking), say what the member can do in the app instead."""

INTENTS = (
    "discovery",       # find/recommend people
    "compatibility",   # why is someone compatible / assess a match
    "remember",        # save a preference or note
    "preferences",     # show/manage saved AI preferences
    "general",         # dating advice, profile tips, small talk
)

CLASSIFY_SYSTEM = """Classify the member's latest message into exactly one intent.
Reply with ONLY JSON: {"intent": "<one of: discovery|compatibility|remember|preferences|general>"}.
- discovery: wants to find, meet, search for or be shown people.
- compatibility: asks why someone is/isn't compatible, or about a specific match's fit.
- remember: asks you to remember/save a fact or preference.
- preferences: asks what you remember about them or wants to change/remove it.
- general: anything else (advice, profile help, greetings)."""


def _classify(user, content: str, history: list[dict]) -> str:
    try:
        parsed, _ = generate_json(
            [
                {"role": "system", "content": CLASSIFY_SYSTEM},
                *[{"role": m["role"], "content": m["content"]} for m in history[-6:]],
                {"role": "user", "content": content},
            ],
            validate=lambda p: {"intent": p.get("intent") if p.get("intent") in INTENTS else "general"},
            max_tokens=60,
            feature="assistant",
            user=user,
        )
        return parsed["intent"]
    except Exception:
        return "general"


def _remember_note(user, content: str) -> str:
    text = content.strip()
    for prefix in ("remember that ", "remember ", "please remember ", "note that "):
        if text.lower().startswith(prefix):
            text = text[len(prefix):]
            break
    if not text:
        return "What would you like me to remember?"
    pref = memory.get_preference(user, "notes")
    notes = list((pref.value or {}).get("items", [])) if pref else []
    if text not in notes:
        notes.append(text[:300])
    notes = notes[-MAX_NOTES:]
    memory.upsert_preference(user, "notes", {"items": notes}, source="assistant")
    return f"Noted — I'll remember that: “{text[:140]}”. You can review or delete it anytime in AI preferences."


def _preferences_summary(user) -> str:
    if not memory.personalization_enabled(user):
        return (
            "AI personalization is turned off for your account, so I'm not using "
            "saved preferences. You can re-enable it in AI preferences."
        )
    prefs = memory.list_preferences(user)
    if not prefs:
        return (
            "I haven't saved any preferences about you yet. Tell me things like "
            "“remember that I prefer serious relationships” and I'll keep them — "
            "you can review or delete them anytime in AI preferences."
        )
    lines = [f"- {p.key.replace('_', ' ')}: {p.value}" for p in prefs[:10]]
    return "Here's what I remember about your preferences:\n" + "\n".join(lines)


def handle_message(user, content: str, conversation: AIConversation | None = None):
    """Process one member message. Returns dict with reply + structured payload."""
    content = (content or "").strip()
    if not conversation:
        conversation = AIConversation.objects.create(user=user, feature=AIConversation.Feature.ASSISTANT)

    user_msg = AIMessage.objects.create(
        conversation=conversation, role=AIMessageRole.USER, content=content,
    )

    refusal = safety.screen_input(content)
    if refusal:
        reply, payload, meta = safety.REFUSAL_MESSAGE, {}, {}
        assistant_msg = AIMessage.objects.create(
            conversation=conversation, role=AIMessageRole.ASSISTANT,
            content=reply, payload=payload,
        )
        return _result(conversation, user_msg, assistant_msg, reply, payload, meta)

    history = [
        {"role": m.role, "content": m.content}
        for m in conversation.messages.order_by("created_at")[:HISTORY_LIMIT]
    ]

    usage = {"prompt_tokens": 0, "completion_tokens": 0}
    provider = model = ""

    def track(result):
        nonlocal provider, model
        u = result.get("usage") or {}
        usage["prompt_tokens"] += u.get("prompt_tokens") or 0
        usage["completion_tokens"] += u.get("completion_tokens") or 0
        provider = provider or result.get("provider", "")
        model = model or result.get("model", "")

    intent = _classify(user, content, history)
    payload: dict = {}

    try:
        if intent == "discovery":
            outcome = matchmaking.discover(user, query_text=content)
            results = outcome["results"]
            payload = {"type": "recommendations", "items": results}
            if results:
                reply = (
                    f"I found {len(results)} people who look promising. "
                    + (outcome.get("query_notes") or "")
                ).strip()
            else:
                reply = (
                    "I searched real eligible profiles but nothing scored high enough "
                    "to recommend right now. Try widening the age range, dropping a "
                    "filter, or telling me more about what matters to you."
                )
            meta = outcome.get("provider") or {}
            provider, model = meta.get("provider", ""), meta.get("model", "")

        elif intent == "compatibility":
            rec = (
                user.ai_recommendations.filter(status="shown")
                .select_related("candidate__profile")
                .order_by("-created_at")
                .first()
            )
            if not rec:
                reply = (
                    "I can explain compatibility once I've recommended someone. "
                    "Tell me who you're looking for and I'll find a few people first."
                )
            else:
                candidate = rec.candidate
                explanation = compatibility.explain_pair(
                    user, candidate, feature="assistant", user=user
                )
                reply = explanation["explanation"]
                payload = {
                    "type": "compatibility",
                    "user_id": str(candidate.id),
                    "recommendation_id": str(rec.id),
                    "score": explanation["score"],
                    "explanation": explanation["explanation"],
                    "explanation_kind": explanation["explanation_kind"],
                    "profile_url": f"/app/profile/{candidate.id}",
                }
                track({"usage": explanation.get("usage") or {}})

        elif intent == "remember":
            reply = _remember_note(user, content)

        elif intent == "preferences":
            reply = _preferences_summary(user)
            payload = {"type": "preferences", "preferences_url": "/app/ai/preferences"}

        else:
            convo = [
                {"role": "system", "content": ASSISTANT_SYSTEM},
                *[{"role": m["role"], "content": m["content"]} for m in history[-8:]],
                {"role": "user", "content": content},
            ]
            result = chat(convo, max_tokens=400, feature="assistant", user=user)
            track(result)
            reply = result["text"].strip() or "I'm not sure how to help with that — try asking me to find someone for you."

    except AIUnavailable:
        reply = (
            "My AI provider is temporarily unavailable, so I can't answer right now. "
            "Please try again in a moment — your discovery feed still works as usual."
        )
        payload = {}

    if not conversation.title:
        conversation.title = content[:80]
        conversation.save(update_fields=["title", "updated_at"])

    assistant_msg = AIMessage.objects.create(
        conversation=conversation,
        role=AIMessageRole.ASSISTANT,
        content=reply,
        payload=payload,
        provider=provider,
        model=model,
        prompt_tokens=usage["prompt_tokens"] or None,
        completion_tokens=usage["completion_tokens"] or None,
    )
    return _result(conversation, user_msg, assistant_msg, reply, payload, {"intent": intent})


def _result(conversation, user_msg, assistant_msg, reply, payload, meta):
    return {
        "conversation_id": str(conversation.id),
        "user_message_id": str(user_msg.id),
        "assistant_message_id": str(assistant_msg.id),
        "reply": reply,
        "payload": payload,
        "meta": meta,
    }
