"""Neon AI Gateway client.

The gateway is OpenAI-compatible on ``<NEON_AI_GATEWAY_BASE_URL>/v1`` and
authenticated with the branch-scoped ``NEON_AI_GATEWAY_TOKEN``. Calls are
branch-scoped: the credentials pulled by ``neon deploy`` point at the
production branch's gateway.
"""
from __future__ import annotations

from typing import Any

import httpx
from django.conf import settings
from rest_framework.exceptions import APIException

GATEWAY_TIMEOUT = 30.0


class AIGatewayUnavailable(APIException):
    status_code = 503
    default_code = "ai_gateway_unavailable"
    default_detail = "The Neon AI Gateway is not available."


def _endpoint(path: str) -> str:
    base = (settings.NEON_AI_GATEWAY_BASE_URL or "").rstrip("/")
    if not base or not settings.NEON_AI_GATEWAY_TOKEN:
        raise AIGatewayUnavailable("The Neon AI Gateway is not configured.")
    return f"{base}{path}"


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {settings.NEON_AI_GATEWAY_TOKEN}"}


def _error_detail(response: httpx.Response) -> str:
    """Pull the most useful message out of a gateway error body."""
    try:
        body: Any = response.json()
    except ValueError:
        return f"HTTP {response.status_code}"
    error = body.get("error") if isinstance(body, dict) else None
    if isinstance(error, dict):
        return str(
            error.get("message")
            or error.get("unavailable_reason")
            or f"HTTP {response.status_code}"
        )
    if isinstance(error, str):
        return error
    return f"HTTP {response.status_code}"


def _request(method: str, path: str, *, payload: dict | None = None, timeout: float = GATEWAY_TIMEOUT) -> dict:
    try:
        response = httpx.request(
            method,
            _endpoint(path),
            headers=_headers(),
            json=payload,
            timeout=timeout,
        )
    except httpx.HTTPError as exc:
        raise AIGatewayUnavailable("Could not reach the Neon AI Gateway.") from exc

    if response.status_code >= 400:
        raise AIGatewayUnavailable(
            f"Neon AI Gateway request failed ({response.status_code}): {_error_detail(response)}"
        )

    try:
        data = response.json()
    except ValueError as exc:
        raise AIGatewayUnavailable("The Neon AI Gateway returned an unreadable response.") from exc
    if not isinstance(data, dict):
        raise AIGatewayUnavailable("The Neon AI Gateway returned an unexpected response.")
    return data


def list_models() -> dict:
    """Return the branch's model catalog (``GET /v1/models``)."""
    return _request("GET", "/v1/models", timeout=10.0)


def chat_completion(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 300,
    model: str | None = None,
) -> str:
    """Run one chat completion through the branch gateway."""
    return chat_completion_full(messages, max_tokens=max_tokens, model=model)["text"]


def chat_completion_full(
    messages: list[dict[str, str]],
    *,
    max_tokens: int = 300,
    model: str | None = None,
) -> dict:
    """Run one chat completion and return text plus token usage when reported."""
    data = _request(
        "POST",
        "/v1/chat/completions",
        payload={
            "model": model or settings.NEON_AI_GATEWAY_MODEL,
            "messages": messages,
            "max_tokens": max_tokens,
        },
    )
    try:
        content = data["choices"][0]["message"]["content"]
    except (KeyError, IndexError, TypeError) as exc:
        raise AIGatewayUnavailable("The Neon AI Gateway returned an unexpected response.") from exc
    if not isinstance(content, str) or not content.strip():
        raise AIGatewayUnavailable("The Neon AI Gateway returned an empty response.")
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return {
        "text": content.strip(),
        "usage": {
            "prompt_tokens": usage.get("prompt_tokens"),
            "completion_tokens": usage.get("completion_tokens"),
        },
    }
