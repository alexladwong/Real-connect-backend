"""Provider-neutral text generation for Real Connect's AI helpers.

The primary provider comes from ``AI_PROVIDER`` (``anthropic``, ``gemini`` or
``neon_ai_gateway``). ``AI_FALLBACK_PROVIDERS`` lists configured alternatives
that are tried, in order, if the primary fails — for example when an Anthropic
workspace has no credit balance. The profile-bio helper only needs text in and
text out, so this adapter keeps the call site independent of the provider.
"""
from __future__ import annotations

import logging

import httpx
from django.conf import settings
from rest_framework.exceptions import APIException

logger = logging.getLogger(__name__)

ANTHROPIC_VERSION = "2023-06-01"
PROVIDER_ALIASES = {
    "claude": "anthropic",
    "google": "gemini",
    "neon": "neon_ai_gateway",
    "gateway": "neon_ai_gateway",
}
SUPPORTED_PROVIDERS = ("anthropic", "gemini", "neon_ai_gateway")


class AIUnavailable(APIException):
    status_code = 503
    default_code = "ai_unavailable"
    default_detail = "The AI service is not available."


def _is_configured(provider: str) -> bool:
    if provider == "anthropic":
        return bool(settings.ANTHROPIC_API_KEY)
    if provider == "gemini":
        return bool(settings.GEMINI_API_KEY)
    if provider == "neon_ai_gateway":
        return bool(settings.NEON_AI_GATEWAY_BASE_URL and settings.NEON_AI_GATEWAY_TOKEN)
    return False


def _normalize_provider(value: str) -> str:
    value = (value or "").strip().lower()
    return PROVIDER_ALIASES.get(value, value)


def active_provider() -> str:
    configured = _normalize_provider(settings.AI_PROVIDER)
    if configured in SUPPORTED_PROVIDERS and _is_configured(configured):
        return configured
    # Backwards-compatible routing when AI_PROVIDER is empty or unavailable.
    for provider in ("neon_ai_gateway", "anthropic", "gemini"):
        if _is_configured(provider):
            return provider
    return ""


def _model_for(provider: str) -> str:
    if provider == "anthropic":
        return settings.ANTHROPIC_MODEL
    if provider == "gemini":
        return settings.GEMINI_MODEL
    return settings.NEON_AI_GATEWAY_MODEL


def active_model() -> str:
    return _model_for(active_provider())


def provider_candidates() -> list[str]:
    """Primary provider plus any configured fallbacks, de-duplicated in order."""
    candidates: list[str] = []
    primary = active_provider()
    if primary:
        candidates.append(primary)
    for item in settings.AI_FALLBACK_PROVIDERS or []:
        provider = _normalize_provider(str(item))
        if provider in SUPPORTED_PROVIDERS and provider not in candidates and _is_configured(provider):
            candidates.append(provider)
    return candidates


def _anthropic_error(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        return str(error.get("message") or error.get("type") or f"HTTP {response.status_code}")[:300]
    return f"HTTP {response.status_code}"


def _anthropic_chat(messages: list[dict[str, str]], *, max_tokens: int) -> dict:
    system = "\n\n".join(
        str(message.get("content") or "")
        for message in messages
        if message.get("role") == "system"
    )
    turns = [
        {"role": message["role"], "content": str(message.get("content") or "")}
        for message in messages
        if message.get("role") in ("user", "assistant")
    ]
    if not turns:
        raise AIUnavailable("The AI request needs at least one user message.")

    payload: dict = {
        "model": settings.ANTHROPIC_MODEL,
        "max_tokens": max_tokens,
        "messages": turns,
    }
    if system:
        payload["system"] = system
    headers = {
        "x-api-key": settings.ANTHROPIC_API_KEY,
        "anthropic-version": ANTHROPIC_VERSION,
        "content-type": "application/json",
        "accept": "application/json",
    }
    if settings.ANTHROPIC_WORKSPACE_ID:
        headers["anthropic-workspace-id"] = settings.ANTHROPIC_WORKSPACE_ID
    try:
        response = httpx.post(
            f"{settings.ANTHROPIC_BASE_URL.rstrip('/')}/v1/messages",
            headers=headers,
            json=payload,
            timeout=settings.AI_PROVIDER_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise AIUnavailable("Could not reach Anthropic. Please try again.") from exc
    if response.status_code >= 400:
        raise AIUnavailable(
            f"Anthropic request failed ({response.status_code}): {_anthropic_error(response)}"
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise AIUnavailable("Anthropic returned an unreadable response.") from exc
    content = data.get("content") if isinstance(data, dict) else None
    if not isinstance(content, list):
        raise AIUnavailable("Anthropic returned an unexpected response.")
    text = "".join(
        str(block.get("text") or "")
        for block in content
        if isinstance(block, dict) and block.get("type") == "text"
    ).strip()
    if not text:
        raise AIUnavailable("Anthropic returned an empty response.")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return {
        "text": text,
        "usage": {
            "prompt_tokens": usage.get("input_tokens"),
            "completion_tokens": usage.get("output_tokens"),
        },
    }


def _gemini_error(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        return str(error.get("message") or error.get("status") or f"HTTP {response.status_code}")[:300]
    return f"HTTP {response.status_code}"


def _gemini_chat(messages: list[dict[str, str]], *, max_tokens: int) -> dict:
    system = "\n\n".join(
        str(message.get("content") or "")
        for message in messages
        if message.get("role") == "system"
    )
    contents = []
    for message in messages:
        role = message.get("role")
        if role not in ("user", "assistant"):
            continue
        contents.append({
            "role": "model" if role == "assistant" else "user",
            "parts": [{"text": str(message.get("content") or "")}],
        })
    if not contents:
        raise AIUnavailable("The AI request needs at least one user message.")

    # Gemini 3 flash spends part of this budget on internal thinking, so a
    # plain max_token budget truncates the three bios mid-sentence.
    payload: dict = {
        "contents": contents,
        "generationConfig": {"maxOutputTokens": max(max_tokens * 8, 4096)},
    }
    if system:
        payload["systemInstruction"] = {"parts": [{"text": system}]}
    try:
        response = httpx.post(
            f"{settings.GEMINI_BASE_URL.rstrip('/')}/models/{settings.GEMINI_MODEL}:generateContent",
            params={"key": settings.GEMINI_API_KEY},
            json=payload,
            timeout=settings.AI_PROVIDER_TIMEOUT,
        )
    except httpx.HTTPError as exc:
        raise AIUnavailable("Could not reach Gemini. Please try again.") from exc
    if response.status_code >= 400:
        raise AIUnavailable(
            f"Gemini request failed ({response.status_code}): {_gemini_error(response)}"
        )
    try:
        data = response.json()
    except ValueError as exc:
        raise AIUnavailable("Gemini returned an unreadable response.") from exc
    candidates = data.get("candidates") if isinstance(data, dict) else None
    if not isinstance(candidates, list) or not candidates:
        raise AIUnavailable("Gemini returned an empty response.")
    if candidates[0].get("finishReason") == "MAX_TOKENS":
        raise AIUnavailable("Gemini response was truncated.")
    parts = candidates[0].get("content", {}).get("parts", [])
    text = "".join(
        str(part.get("text") or "")
        for part in parts
        if isinstance(part, dict) and not part.get("thought")
    ).strip()
    if not text:
        raise AIUnavailable("Gemini returned an empty response.")
    usage = data.get("usageMetadata") if isinstance(data.get("usageMetadata"), dict) else {}
    return {
        "text": text,
        "usage": {
            "prompt_tokens": usage.get("promptTokenCount"),
            "completion_tokens": usage.get("candidatesTokenCount"),
        },
    }


def _chat_with_provider(provider: str, messages: list[dict[str, str]], *, max_tokens: int) -> dict:
    if provider == "anthropic":
        return _anthropic_chat(messages, max_tokens=max_tokens)
    if provider == "gemini":
        return _gemini_chat(messages, max_tokens=max_tokens)
    if provider == "neon_ai_gateway":
        from integrations.ai_gateway import (
            AIGatewayUnavailable,
            chat_completion_full as gateway_chat_completion_full,
        )

        try:
            result = gateway_chat_completion_full(messages, max_tokens=max_tokens)
            return {"text": result["text"], "usage": result.get("usage") or {}}
        except AIGatewayUnavailable as exc:
            raise AIUnavailable(str(exc)) from exc
    raise AIUnavailable(f"Unsupported AI provider: {provider}")


def generate_text(messages: list[dict[str, str]], *, max_tokens: int = 350) -> dict:
    """Generate text and report which provider/model actually served it."""
    candidates = provider_candidates()
    if not candidates:
        raise AIUnavailable("No AI provider is configured.")
    errors: list[str] = []
    for provider in candidates:
        try:
            result = _chat_with_provider(provider, messages, max_tokens=max_tokens)
            return {
                "text": result["text"],
                "provider": provider,
                "model": _model_for(provider),
                "usage": result.get("usage") or {},
            }
        except AIUnavailable as exc:
            errors.append(f"{provider}: {exc}")
            logger.warning("AI provider %s failed: %s", provider, exc)
    raise AIUnavailable("All AI providers were unavailable. " + " | ".join(errors[-2:]))


def chat_completion(messages: list[dict[str, str]], *, max_tokens: int = 350) -> str:
    """Generate just the text (compatibility helper)."""
    return generate_text(messages, max_tokens=max_tokens)["text"]


def provider_status() -> dict:
    """Small, safe status object for the /api/v1/ai/status/ probe."""
    provider = active_provider()
    if not provider:
        return {"provider": "", "model": "", "ready": False}
    result = {
        "provider": provider,
        "model": active_model(),
        "ready": True,
        "fallback_providers": [
            item for item in provider_candidates() if item != provider
        ],
    }
    if provider == "neon_ai_gateway":
        from integrations.ai_gateway import AIGatewayUnavailable, list_models

        try:
            catalog = list_models()
        except AIGatewayUnavailable as exc:
            result["ready"] = False
            result["error"] = str(exc)
            return result
        models = catalog.get("data") or []
        enabled = [
            model.get("id")
            for model in models
            if isinstance(model, dict) and model.get("enabled")
        ]
        result["total_models"] = len(models)
        result["enabled_models"] = enabled
        result["ready"] = bool(enabled)
    return result
