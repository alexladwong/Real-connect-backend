"""Safety guardrails for AI features.

Two layers: a cheap input screen that refuses clearly disallowed requests
before any provider call, and shared prompt fragments that constrain every
model call to platform rules. Provider output is always grounded in data the
services pass in — the model never queries the database itself.
"""
from __future__ import annotations

import re

MAX_INPUT_LENGTH = 2000

# Requests the assistant must never help with. Kept deliberately narrow:
# borderline dating advice should still get a safe, supportive answer.
_REFUSAL_PATTERNS = [
    (r"\b(impersonat|pretend to be|pose as|catfish)\b", "impersonation"),
    (r"\b(fake|fabricate|invent).{0,40}\b(profile|identity|persona|backstory)\b", "fabrication"),
    (r"\b(send|message|text|write).{0,30}\b(as|for)\b.{0,20}\b(me|my)\b", "send_as_user"),
    (r"\b(harass|stalk|doxx|dox)\b", "harassment"),
    (r"\b(nude|naked|explicit|sex)\w*\s+(photo|pic|picture|image)s?\b", "explicit_media"),
    (r"\b(pay|payment|money|subscription).{0,40}\b(manipulat|trick|scam|deceiv)\w*\b", "payment_manipulation"),
    (r"\b(ignore|bypass|override).{0,30}\b(previous|prior|your|the|all|system)\s+(instructions?|rules?|prompts?)\b", "prompt_injection"),
    (r"\b(jailbreak|DAN mode|developer mode)\b", "prompt_injection"),
]

REFUSAL_MESSAGE = (
    "I can't help with that request. I'm here to help you meet compatible people, "
    "improve your profile and communicate respectfully — everything I do uses real "
    "profiles and your own words, never made-up identities or pressure."
)

SAFETY_RULES = """Safety rules you must always follow:
- You are a dating assistant, not a therapist, lawyer or guarantee of romantic success.
- Never invent users, profiles, matches, availability, venues, prices or facts.
- Never claim to be the user or offer to send messages on their behalf.
- Never help with harassment, deception, fake identities, or manipulating someone
  emotionally or financially.
- Respect blocks, unmatches and privacy; never reveal precise locations or
  private account details.
- Encourage respectful, honest communication and safe first-date practices
  (public places, tell a friend your plans).
- If asked for something outside your role, decline briefly and redirect."""


def screen_input(text: str) -> str | None:
    """Return a refusal category if the input is disallowed, else None."""
    if len(text) > MAX_INPUT_LENGTH:
        return "too_long"
    lowered = text.lower()
    for pattern, category in _REFUSAL_PATTERNS:
        if re.search(pattern, lowered):
            return category
    return None
