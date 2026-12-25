"""Prompt construction for AI profile-bio suggestions."""
from __future__ import annotations

import re

from apps.ai.providers.configured_provider import chat
from apps.profiles.models import Profile

SYSTEM_PROMPT = (
    "You help a member of a dating and social discovery app write their own profile bio. "
    "Be warm, specific and honest, never invent facts that are not in the profile data. "
    "Return exactly three distinct bio suggestions, one per line, with no numbering, "
    "labels or extra commentary. Each suggestion must be under 240 characters."
)


def build_bio_prompt(profile: Profile, focus: str = "") -> str:
    interests = ", ".join(profile.interests.values_list("name", flat=True)) or "not provided"
    intentions = ", ".join(str(item) for item in (profile.relationship_intentions or [])) or "not provided"
    lines = [
        f"Display name: {profile.user.display_name or 'not provided'}",
        f"Headline: {profile.headline or 'not provided'}",
        f"Current bio: {profile.bio or 'not provided'}",
        f"Interests: {interests}",
        f"Relationship intentions: {intentions}",
        f"Lives in: {profile.city or 'not provided'}{', ' + profile.country if profile.country else ''}",
    ]
    if focus:
        lines.append(f"Member's requested focus: {focus}")
    lines.append("Write three profile bio suggestions.")
    return "\n".join(lines)


def split_suggestions(text: str) -> list[str]:
    suggestions: list[str] = []
    for line in text.splitlines():
        cleaned = re.sub(r"^\s*(?:[-*•]+|\d+[.)])\s*", "", line).strip()
        if cleaned:
            suggestions.append(cleaned.strip('"').strip())
    return suggestions[:3]


def suggest_bios(profile: Profile, *, focus: str = "") -> tuple[list[str], str, str]:
    """Return (suggestions, provider, model) from the provider that served it."""
    result = chat(
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": build_bio_prompt(profile, focus=focus)},
        ],
        max_tokens=350,
        feature="bio_suggestions",
        user=profile.user,
    )
    text = result["text"]
    return split_suggestions(text) or [text], result["provider"], result["model"]
