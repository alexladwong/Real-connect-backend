"""The configured provider: wraps integrations.ai_provider with usage tracking
and structured-JSON generation shared by every AI feature."""
from __future__ import annotations

import json
import logging
import re
import time
from typing import Any, Callable

from django.conf import settings
from rest_framework.exceptions import APIException

from apps.ai.models import AIUsageEvent, AIUsageStatus
from integrations.ai_provider import AIUnavailable, generate_text

logger = logging.getLogger(__name__)


class AIInvalidOutput(APIException):
    status_code = 502
    default_code = "ai_invalid_output"
    default_detail = "The AI returned an unusable response."


def _estimate_cost(provider: str, model: str, usage: dict) -> float:
    prompt_tokens = usage.get("prompt_tokens") or 0
    completion_tokens = usage.get("completion_tokens") or 0
    return (
        prompt_tokens * settings.AI_COST_PER_1M_INPUT_TOKENS
        + completion_tokens * settings.AI_COST_PER_1M_OUTPUT_TOKENS
    ) / 1_000_000


def _record_usage(
    *,
    user,
    feature: str,
    result: dict | None,
    latency_ms: int,
    error: str = "",
) -> None:
    try:
        usage = (result or {}).get("usage") or {}
        AIUsageEvent.objects.create(
            user=user if getattr(user, "is_authenticated", False) else None,
            feature=feature,
            provider=(result or {}).get("provider", ""),
            model=(result or {}).get("model", ""),
            prompt_tokens=usage.get("prompt_tokens") or 0,
            completion_tokens=usage.get("completion_tokens") or 0,
            latency_ms=latency_ms,
            estimated_cost_usd=_estimate_cost(
                (result or {}).get("provider", ""),
                (result or {}).get("model", ""),
                usage,
            ),
            status=AIUsageStatus.ERROR if error else AIUsageStatus.OK,
            error=error[:300],
        )
    except Exception:  # usage logging must never break the request
        logger.exception("Failed to record AI usage event")


def chat(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 600,
    feature: str = "assistant",
    user=None,
) -> dict:
    """Generate a chat completion. Returns {text, provider, model, usage}.

    Raises ``AIUnavailable`` when no provider can serve the request; the
    failure is still recorded as a usage event for monitoring.
    """
    started = time.monotonic()
    try:
        result = generate_text(messages, max_tokens=max_tokens)
    except AIUnavailable as exc:
        _record_usage(
            user=user, feature=feature, result=None,
            latency_ms=int((time.monotonic() - started) * 1000), error=str(exc),
        )
        raise
    _record_usage(
        user=user, feature=feature, result=result,
        latency_ms=int((time.monotonic() - started) * 1000),
    )
    return result


_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extract_json(text: str) -> Any:
    """Parse JSON from a model reply, tolerating markdown code fences."""
    cleaned = _FENCE_RE.sub("", text.strip())
    # Fall back to the first {...} or [...] block if stray prose surrounds it.
    if not cleaned.startswith(("{", "[")):
        match = re.search(r"[\[{].*[\]}]", cleaned, re.DOTALL)
        if match:
            cleaned = match.group(0)
    return json.loads(cleaned)


def generate_json(
    messages: list[dict[str, str]],
    *,
    validate: Callable[[Any], Any] | None = None,
    max_tokens: int = 800,
    feature: str = "assistant",
    user=None,
) -> tuple[Any, dict]:
    """Generate structured JSON. ``validate`` normalizes the parsed payload or
    raises ``ValueError``; one corrective retry is attempted before failing."""
    convo = list(messages)
    last_error = ""
    for attempt in range(2):
        if attempt:
            convo = messages + [
                {
                    "role": "user",
                    "content": (
                        "Your previous reply was not valid for the requested schema. "
                        "Reply with ONLY a single valid JSON object matching the "
                        "instructions, no prose or markdown."
                    ),
                },
            ]
        result = chat(convo, max_tokens=max_tokens, feature=feature, user=user)
        try:
            parsed = extract_json(result["text"])
            if validate is not None:
                parsed = validate(parsed)
            return parsed, result
        except (ValueError, TypeError, json.JSONDecodeError) as exc:
            last_error = str(exc)
            logger.info("AI JSON parse/validation failed (attempt %s): %s", attempt + 1, exc)
    raise AIInvalidOutput(f"The AI returned an unusable structured response: {last_error[:200]}")
