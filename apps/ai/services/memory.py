"""User-controlled AI memory: preferences the member can view, correct or delete.

Nothing sensitive is inferred — entries are only created from explicit user
statements via the preferences API (or later, confirmed assistant suggestions).
"""
from __future__ import annotations

from apps.ai.models import AIPreference, AIUserSettings

MAX_PREFERENCES = 50
MAX_VALUE_BYTES = 4000

# Well-known keys the product understands; arbitrary slug keys are allowed so
# the assistant can remember free-form dating preferences.
KNOWN_KEYS = {
    "relationship_intention",
    "interests",
    "communication_style",
    "date_activities",
    "discovery_notes",
    "location_preference",
    "languages",
}


def get_settings(user) -> AIUserSettings:
    settings_obj, _ = AIUserSettings.objects.get_or_create(user=user)
    return settings_obj


def personalization_enabled(user) -> bool:
    return get_settings(user).personalization_enabled


def memory_enabled(user) -> bool:
    return get_settings(user).memory_enabled


def list_preferences(user, *, include_disabled: bool = False) -> list[AIPreference]:
    qs = AIPreference.objects.filter(user=user)
    if not include_disabled:
        qs = qs.filter(enabled=True)
    return list(qs.order_by("key"))


def get_preference(user, key: str) -> AIPreference | None:
    return AIPreference.objects.filter(user=user, key=key).first()


def upsert_preference(user, key: str, value, *, source: str = "user") -> AIPreference:
    import json

    serialized = json.dumps(value, default=str)
    if len(serialized) > MAX_VALUE_BYTES:
        raise ValueError("Preference value is too large.")
    pref, _ = AIPreference.objects.update_or_create(
        user=user,
        key=key,
        defaults={"value": value, "source": source, "enabled": True},
    )
    return pref


def delete_preference(user, key: str | None = None) -> int:
    qs = AIPreference.objects.filter(user=user)
    if key:
        qs = qs.filter(key=key)
    deleted, _ = qs.delete()
    return deleted


def count_preferences(user) -> int:
    return AIPreference.objects.filter(user=user).count()
