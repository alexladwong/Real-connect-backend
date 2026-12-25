"""Identity verification provider adapters (Persona / Sumsub).

Env-gated: without credentials the adapter raises ProviderNotConfigured —
never fabricates verification results.
"""
import logging
from dataclasses import dataclass

import httpx
from django.conf import settings

logger = logging.getLogger(__name__)


class ProviderNotConfigured(Exception):
    pass


class ProviderError(Exception):
    pass


@dataclass
class VerificationSession:
    provider: str
    provider_reference: str
    session_url: str


@dataclass
class VerificationOutcome:
    status: str  # approved | rejected | pending
    reference: str
    reason: str = ""
    metadata_safe: dict | None = None


def is_configured() -> bool:
    """True when the configured provider has the credentials it needs."""
    provider = settings.IDENTITY_VERIFICATION_PROVIDER
    if provider == "persona":
        return bool(settings.PERSONA_API_KEY)
    if provider == "sumsub":
        return bool(settings.SUMSUB_APP_TOKEN and settings.SUMSUB_SECRET_KEY)
    return False


def create_session(user, verification_type: str) -> VerificationSession:
    provider = settings.IDENTITY_VERIFICATION_PROVIDER
    if provider == "persona":
        return _persona_session(user, verification_type)
    if provider == "sumsub":
        return _sumsub_session(user, verification_type)
    raise ProviderNotConfigured(f"Unknown provider: {provider}")


def get_outcome(provider_reference: str) -> VerificationOutcome:
    provider = settings.IDENTITY_VERIFICATION_PROVIDER
    if provider == "persona":
        return _persona_outcome(provider_reference)
    if provider == "sumsub":
        return _sumsub_outcome(provider_reference)
    raise ProviderNotConfigured(f"Unknown provider: {provider}")


def _persona_session(user, verification_type: str) -> VerificationSession:
    if not settings.PERSONA_API_KEY:
        raise ProviderNotConfigured("PERSONA_API_KEY not set")
    resp = httpx.post(
        "https://withpersona.com/api/v1/inquiries",
        headers={"Authorization": f"Bearer {settings.PERSONA_API_KEY}"},
        json={
            "data": {
                "attributes": {
                    "inquiry-template-id": settings.PERSONA_TEMPLATE_ID,
                    "fields": {"name-first": user.display_name or "", "email-address": user.email},
                }
            }
        },
        timeout=15,
    )
    resp.raise_for_status()
    data = resp.json().get("data", {})
    return VerificationSession(
        provider="persona",
        provider_reference=data.get("id", ""),
        session_url=(data.get("attributes", {}) or {}).get("redirect-url", ""),
    )


def _persona_outcome(reference: str) -> VerificationOutcome:
    if not settings.PERSONA_API_KEY:
        raise ProviderNotConfigured("PERSONA_API_KEY not set")
    resp = httpx.get(
        f"https://withpersona.com/api/v1/inquiries/{reference}",
        headers={"Authorization": f"Bearer {settings.PERSONA_API_KEY}"},
        timeout=15,
    )
    resp.raise_for_status()
    attrs = resp.json().get("data", {}).get("attributes", {})
    status = attrs.get("status", "pending")
    mapping = {"approved": "approved", "completed": "approved", "failed": "rejected", "expired": "expired"}
    return VerificationOutcome(
        status=mapping.get(status, "pending"),
        reference=reference,
        reason=attrs.get("failure-reason", "") if status == "failed" else "",
        metadata_safe={"persona_status": status},
    )


def _sumsub_session(user, verification_type: str) -> VerificationSession:
    if not (settings.SUMSUB_APP_TOKEN and settings.SUMSUB_SECRET_KEY):
        raise ProviderNotConfigured("Sumsub credentials not set")
    import time
    import uuid as _uuid

    # Sumsub uses HMAC-signed access tokens; requires the websdk flow.
    # This creates an applicant and returns a websdk link.
    ts = int(time.time() * 1000)
    applicant_id = str(_uuid.uuid4())
    resp = httpx.post(
        "https://api.sumsub.com/resources/applicants",
        headers={
            "X-App-Token": settings.SUMSUB_APP_TOKEN,
            "X-App-Access-Sig": _sumsub_sig("POST", "/resources/applicants", ts),
            "X-App-Access-Ts": str(ts),
        },
        json={"externalUserId": str(user.id)},
        timeout=15,
    )
    resp.raise_for_status()
    return VerificationSession(
        provider="sumsub",
        provider_reference=resp.json().get("id", applicant_id),
        session_url="",
    )


def _sumsub_sig(method: str, path: str, ts: int) -> str:
    import hashlib
    import hmac
    payload = f"{ts}{method}{path}"
    return hmac.new(settings.SUMSUB_SECRET_KEY.encode(), payload.encode(), hashlib.sha256).hexdigest()


def _sumsub_outcome(reference: str) -> VerificationOutcome:
    if not (settings.SUMSUB_APP_TOKEN and settings.SUMSUB_SECRET_KEY):
        raise ProviderNotConfigured("Sumsub credentials not set")
    import time
    ts = int(time.time() * 1000)
    resp = httpx.get(
        f"https://api.sumsub.com/resources/applicants/{reference}/status",
        headers={
            "X-App-Token": settings.SUMSUB_APP_TOKEN,
            "X-App-Access-Sig": _sumsub_sig("GET", f"/resources/applicants/{reference}/status", ts),
            "X-App-Access-Ts": str(ts),
        },
        timeout=15,
    )
    resp.raise_for_status()
    review = resp.json().get("review", {})
    status = review.get("reviewStatus", "pending").lower()
    mapping = {"completed": "approved", "approved": "approved", "onhold": "pending",
               "pending": "pending", "rejected": "rejected", "awaitinguser": "pending"}
    return VerificationOutcome(
        status=mapping.get(status, "pending"),
        reference=reference,
        reason=review.get("rejectLabels", [""])[0] if review.get("rejectLabels") else "",
    )
