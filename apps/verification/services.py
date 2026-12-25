"""Verification workflow services."""
import logging

from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.verification.models import (
    VerificationEvent,
    VerificationRequest,
    VerificationStatus,
    VerificationType,
)

logger = logging.getLogger(__name__)


def request_identity_verification(user, verification_type: str = "identity") -> VerificationRequest:
    # Manual review needs no external provider — staff approve it in the
    # admin portal. Provider-backed types still require real credentials.
    if verification_type == VerificationType.MANUAL:
        vreq = VerificationRequest.objects.create(
            user=user,
            type=verification_type,
            provider="manual",
            provider_reference="",
            provider_session_url="",
        )
        VerificationEvent.objects.create(
            verification=vreq, from_status="", to_status=VerificationStatus.PENDING,
            note="Manual review requested",
        )
        return vreq

    from integrations.identity_verification import ProviderNotConfigured, create_session

    try:
        session = create_session(user, verification_type)
    except ProviderNotConfigured as exc:
        raise ValidationError({"detail": str(exc)})

    vreq = VerificationRequest.objects.create(
        user=user,
        type=verification_type,
        provider=session.provider,
        provider_reference=session.provider_reference,
        provider_session_url=session.session_url,
    )
    VerificationEvent.objects.create(
        verification=vreq, from_status="", to_status=VerificationStatus.PENDING,
        note="Verification session created",
    )
    return vreq


def apply_outcome(vreq: VerificationRequest, outcome_status: str,
                  reason: str = "", actor=None, provider_payload_ref: str = "",
                  metadata_safe: dict | None = None) -> VerificationRequest:
    """Transition a verification request; keeps append-only event history."""
    valid = {VerificationStatus.PENDING, VerificationStatus.IN_REVIEW,
             VerificationStatus.APPROVED, VerificationStatus.REJECTED, VerificationStatus.EXPIRED}
    if outcome_status not in valid:
        raise ValidationError({"status": "Invalid status."})

    with transaction.atomic():
        previous = vreq.status
        vreq.status = outcome_status
        if reason:
            vreq.rejection_reason = reason
        if metadata_safe:
            vreq.metadata_safe = metadata_safe
        if outcome_status in (VerificationStatus.APPROVED, VerificationStatus.REJECTED):
            vreq.reviewed_at = timezone.now()
            if actor:
                vreq.reviewed_by = actor
        vreq.save()

        VerificationEvent.objects.create(
            verification=vreq, from_status=previous, to_status=outcome_status,
            actor=actor, note=reason, provider_payload_ref=provider_payload_ref,
        )

        # Reflect approval on the profile badge level
        if outcome_status == VerificationStatus.APPROVED and vreq.type == VerificationType.IDENTITY:
            profile = getattr(vreq.user, "profile", None)
            if profile and profile.verification_level in ("none", "email"):
                profile.verification_level = "identity"
                profile.save(update_fields=["verification_level", "updated_at"])
    return vreq


def sync_provider_outcome(provider_reference: str) -> VerificationRequest | None:
    """Pull latest outcome from the provider for a pending request."""
    vreq = VerificationRequest.objects.filter(
        provider_reference=provider_reference,
    ).exclude(status__in=[VerificationStatus.APPROVED, VerificationStatus.REJECTED]).first()
    if not vreq:
        return None
    from integrations.identity_verification import get_outcome
    try:
        outcome = get_outcome(provider_reference)
    except Exception:
        logger.warning("Provider outcome sync failed", exc_info=True)
        return None
    return apply_outcome(
        vreq, outcome.status, reason=outcome.reason,
        metadata_safe=outcome.metadata_safe,
    )
