"""Payment services: checkout, webhooks, refunds."""
import logging
import uuid
from datetime import datetime, timezone as dt_timezone

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework.exceptions import ValidationError

from apps.payments.models import Payment, PaymentEvent, PaymentStatus, Refund, RefundStatus
from apps.subscriptions.models import MembershipPlan, Subscription, SubscriptionStatus
from apps.subscriptions.services import activate_subscription, sync_subscription_from_provider

logger = logging.getLogger(__name__)


def create_checkout(user, plan: MembershipPlan):
    """Create a Stripe Checkout session for international card payment (USD)."""
    from integrations.payments import PaymentNotConfigured, create_checkout_session

    if not (settings.STRIPE_SECRET_KEY and settings.STRIPE_WEBHOOK_SECRET):
        raise ValidationError({"detail": "Card payments are not configured yet."})
    try:
        session = create_checkout_session(
            customer_email=user.email,
            price_id=plan.stripe_price_id,
            unit_amount_cents=plan.price_cents,
            currency=plan.currency,
            billing_cycle=plan.billing_cycle,
            product_name=f"{plan.name} membership",
            success_url=f"{settings.FRONTEND_URL}/billing/success?session_id={{CHECKOUT_SESSION_ID}}",
            cancel_url=f"{settings.FRONTEND_URL}/billing/cancel",
            client_reference_id=str(user.id),
            metadata={"plan_tier": plan.tier, "user_id": str(user.id)},
        )
    except PaymentNotConfigured as exc:
        raise ValidationError({"detail": str(exc)})

    Payment.objects.create(
        user=user,
        subscription=None,
        provider="stripe",
        provider_checkout_id=session.id,
        amount_cents=plan.price_cents,
        currency=plan.currency,
        status=PaymentStatus.PENDING,
        description=f"{plan.name} subscription",
        metadata_safe={"plan_tier": plan.tier, "plan_id": str(plan.id)},
    )
    return session


def gosente_callback_url() -> str:
    """Public URL GosentePay POSTs the deposit result to."""
    if settings.GOSENTE_CALLBACK_URL:
        return settings.GOSENTE_CALLBACK_URL
    return f"{settings.API_BASE_URL.rstrip('/')}/api/v1/payments/gosente/webhook/"


def create_mobile_money_checkout(user, plan: MembershipPlan, phone: str) -> Payment:
    """Start a GosentePay UGX deposit (STK prompt) for a membership plan.

    The returned Payment is pending until GosentePay confirms it via the
    verified transaction status (callback and/or frontend polling).
    """
    from apps.subscriptions.services import plan_price_ugx
    from integrations import gosente
    from integrations.payments import PaymentNotConfigured

    if plan.tier == "free" or plan.price_cents <= 0:
        raise ValidationError({"plan": "The free plan does not need a checkout."})
    if not gosente.is_configured():
        raise ValidationError({"detail": "Mobile money payments are not configured yet."})
    amount_ugx = plan_price_ugx(plan)
    if amount_ugx < gosente.MIN_AMOUNT_UGX:
        raise ValidationError({"plan": "This plan is below the mobile-money minimum."})
    try:
        normalized_phone = gosente.normalize_ug_phone(phone)
    except gosente.GosenteError as exc:
        raise ValidationError({"phone": str(exc)})

    ref = f"rc-{uuid.uuid4().hex}"
    payment = Payment.objects.create(
        user=user,
        subscription=None,
        provider="gosente",
        provider_checkout_id=ref,
        amount_cents=amount_ugx * 100,
        currency="UGX",
        status=PaymentStatus.PENDING,
        description=f"{plan.name} membership",
        metadata_safe={
            "plan_tier": plan.tier,
            "plan_id": str(plan.id),
            "phone": normalized_phone,
        },
    )
    try:
        result = gosente.request_deposit(
            phone=normalized_phone,
            amount_ugx=amount_ugx,
            email=user.email,
            ref=ref,
            callback=gosente_callback_url(),
        )
    except (PaymentNotConfigured, gosente.GosenteError) as exc:
        payment.status = PaymentStatus.FAILED
        payment.save(update_fields=["status", "updated_at"])
        raise ValidationError({"detail": str(exc)}) from exc

    payment.provider_payment_id = str(
        result.get("gateway_reference") or result.get("transaction_id") or ""
    )[:120]
    payment.metadata_safe = {
        **payment.metadata_safe,
        "channel": result.get("channel") or "",
        "gosente_message": str(result.get("message") or ""),
    }
    payment.save(update_fields=["provider_payment_id", "metadata_safe", "updated_at"])
    return payment


def _activate_gosente_payment(payment: Payment, status_data: dict) -> Payment:
    """Activate a verified successful GosentePay deposit (idempotent)."""
    from dateutil.relativedelta import relativedelta

    from apps.subscriptions.services import activate_subscription

    expected_ugx = payment.amount_cents // 100
    paid = status_data.get("credited")
    if paid is None:
        paid = status_data.get("amount")
    try:
        paid_ugx = int(paid) if paid is not None else None
    except (TypeError, ValueError):
        paid_ugx = None

    with transaction.atomic():
        locked = Payment.objects.select_for_update().select_related("user").get(pk=payment.pk)
        if locked.status == PaymentStatus.SUCCEEDED:
            return locked
        if paid_ugx is not None and paid_ugx < expected_ugx:
            logger.error(
                "GosentePay payment %s underpaid: expected %s UGX, got %s UGX",
                locked.id, expected_ugx, paid_ugx,
            )
            locked.status = PaymentStatus.FAILED
            locked.save(update_fields=["status", "updated_at"])
            raise ValidationError({"detail": "The mobile-money amount did not match the plan price."})

        metadata = locked.metadata_safe or {}
        if metadata.get("purpose") == "points_purchase":
            locked.status = PaymentStatus.SUCCEEDED
            locked.paid_at = timezone.now()
            locked.save(update_fields=["status", "paid_at", "updated_at"])
            from apps.wallet.services import fulfill_points_payment

            fulfill_points_payment(locked)
            return locked
        plan = None
        if metadata.get("plan_id"):
            plan = MembershipPlan.objects.filter(id=metadata["plan_id"], is_active=True).first()
        if plan is None and metadata.get("plan_tier"):
            plan = MembershipPlan.objects.filter(tier=metadata["plan_tier"], is_active=True).first()
        if plan is None:
            raise ValidationError({"plan": "The membership plan is no longer available."})

        start = timezone.now()
        delta = relativedelta(years=1) if plan.billing_cycle == "yearly" else relativedelta(months=1)
        subscription = activate_subscription(
            user=locked.user,
            plan=plan,
            provider="gosente",
            provider_subscription_id=locked.provider_checkout_id,
            period_end=start + delta,
        )
        locked.subscription = subscription
        locked.status = PaymentStatus.SUCCEEDED
        locked.paid_at = start
        locked.save(update_fields=["subscription", "status", "paid_at", "updated_at"])
        return locked


def refresh_gosente_payment(payment: Payment) -> Payment:
    """Verify and apply the live GosentePay status to a pending deposit."""
    from integrations import gosente

    if payment.provider != "gosente":
        raise ValidationError({"payment": "Not a mobile-money payment."})
    if payment.status in (
        PaymentStatus.SUCCEEDED,
        PaymentStatus.REFUNDED,
        PaymentStatus.PARTIALLY_REFUNDED,
    ):
        return payment

    data = gosente.transaction_status(payment.provider_checkout_id)
    outcome = gosente.classify_transaction(data)
    if outcome == "succeeded":
        return _activate_gosente_payment(payment, data)
    if outcome == "failed":
        if payment.status != PaymentStatus.FAILED:
            payment.status = PaymentStatus.FAILED
            payment.save(update_fields=["status", "updated_at"])
    return payment


def process_webhook_event(event) -> bool:
    """Handle a verified Stripe event. Idempotent via PaymentEvent.event_id."""
    event_id = event.get("id", "")
    event_type = event.get("type", "")
    if not event_id:
        return False

    with transaction.atomic():
        record, created = PaymentEvent.objects.get_or_create(
            event_id=event_id,
            defaults={"provider": "stripe", "event_type": event_type, "payload": event},
        )
        if not created:
            if record.processed:
                return True  # duplicate delivery — already handled
            record.payload = event
            record.save(update_fields=["payload"])

        try:
            _dispatch_event(event_type, event)
            record.processed = True
            record.processed_at = timezone.now()
            record.save(update_fields=["processed", "processed_at", "updated_at"])
        except Exception as exc:
            record.error = str(exc)[:1000]
            record.save(update_fields=["error", "updated_at"])
            logger.exception("Webhook event %s failed", event_id)
            raise
    return True


def _dispatch_event(event_type: str, event: dict):
    obj = event.get("data", {}).get("object", {})

    if event_type == "checkout.session.completed":
        _on_checkout_completed(obj)
    elif event_type in ("customer.subscription.created", "customer.subscription.updated"):
        _on_subscription_updated(obj)
    elif event_type == "customer.subscription.deleted":
        _on_subscription_deleted(obj)
    elif event_type == "invoice.payment_failed":
        _on_invoice_failed(obj)
    elif event_type == "invoice.paid":
        _on_invoice_paid(obj)
    elif event_type == "charge.refunded":
        _on_charge_refunded(obj)


def _on_checkout_completed(session: dict):
    metadata = session.get("metadata") or {}
    if metadata.get("purpose") == "points_purchase":
        _on_points_checkout_completed(session)
        return
    user_id = session.get("client_reference_id") or metadata.get("user_id")
    plan_tier = metadata.get("plan_tier")
    if not user_id or not plan_tier:
        return
    from apps.accounts.models import User
    user = User.objects.filter(id=user_id).first()
    plan = MembershipPlan.objects.filter(tier=plan_tier, is_active=True).first()
    if not user or not plan:
        return

    sub_id = session.get("subscription")
    # Only grant entitlements once Stripe confirms payment (or none required,
    # e.g. free trial). Async payment methods complete the session unpaid and
    # are activated later via customer.subscription.* / invoice.paid events.
    if session.get("payment_status") not in ("paid", "no_payment_required"):
        logger.info("Checkout session %s completed with payment_status=%s; deferring activation",
                    session.get("id"), session.get("payment_status"))
        return
    activate_subscription(
        user=user, plan=plan, provider="stripe",
        provider_subscription_id=sub_id or "",
        period_end=None,
    )
    Payment.objects.filter(provider_checkout_id=session.get("id")).update(
        status=PaymentStatus.SUCCEEDED, paid_at=timezone.now(),
    )


def _on_points_checkout_completed(session: dict):
    """Credit the wallet for a completed one-off coin purchase (Stripe)."""
    if session.get("payment_status") not in ("paid", "no_payment_required"):
        logger.info("Points checkout %s completed unpaid; deferring", session.get("id"))
        return
    payment = Payment.objects.filter(provider_checkout_id=session.get("id")).first()
    if payment is None:
        logger.warning("Points checkout session %s has no matching Payment", session.get("id"))
        return
    with transaction.atomic():
        locked = Payment.objects.select_for_update().get(pk=payment.pk)
        if locked.status == PaymentStatus.SUCCEEDED:
            return
        locked.status = PaymentStatus.SUCCEEDED
        locked.paid_at = timezone.now()
        if session.get("payment_intent"):
            locked.provider_payment_id = session["payment_intent"]
        locked.save(update_fields=["status", "paid_at", "provider_payment_id", "updated_at"])
        from apps.wallet.services import fulfill_points_payment

        fulfill_points_payment(locked)


def _on_subscription_updated(sub: dict):
    provider_id = sub.get("id", "")
    status_map = {
        "active": SubscriptionStatus.ACTIVE,
        "trialing": SubscriptionStatus.TRIALING,
        "past_due": SubscriptionStatus.PAST_DUE,
        "canceled": SubscriptionStatus.CANCELED,
        "unpaid": SubscriptionStatus.PAST_DUE,
        "incomplete": SubscriptionStatus.PAST_DUE,
        "incomplete_expired": SubscriptionStatus.EXPIRED,
        "paused": SubscriptionStatus.CANCELED,
    }
    from datetime import datetime
    period_end = None
    if sub.get("current_period_end"):
        period_end = datetime.fromtimestamp(sub["current_period_end"], tz=timezone.utc)
    mapped = status_map.get(sub.get("status", ""))
    sub_record = sync_subscription_from_provider(
        provider_id,
        status=mapped,
        period_end=period_end,
        cancel_at_period_end=sub.get("cancel_at_period_end", False),
    )
    if sub_record is None and mapped in (SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIALING):
        # No local record (e.g. checkout.session.completed arrived unpaid, or
        # event ordering). Reconstruct from subscription metadata.
        _activate_from_stripe_subscription(sub, period_end=period_end)


def _activate_from_stripe_subscription(sub: dict, period_end=None):
    """Create a local Subscription from a Stripe subscription object."""
    metadata = sub.get("metadata") or {}
    user_id = metadata.get("user_id")
    plan_tier = metadata.get("plan_tier")
    if not user_id or not plan_tier:
        return
    from apps.accounts.models import User
    user = User.objects.filter(id=user_id).first()
    plan = MembershipPlan.objects.filter(tier=plan_tier, is_active=True).first()
    if not user or not plan:
        return
    status_map = {"active": SubscriptionStatus.ACTIVE, "trialing": SubscriptionStatus.TRIALING}
    mapped = status_map.get(sub.get("status", ""), SubscriptionStatus.ACTIVE)
    activate_subscription(
        user=user, plan=plan, provider="stripe",
        provider_subscription_id=sub.get("id", ""),
        provider_customer_id=sub.get("customer", "") or "",
        period_end=period_end,
    )
    Subscription.objects.filter(
        user=user, provider_subscription_id=sub.get("id", "")
    ).update(status=mapped, cancel_at_period_end=bool(sub.get("cancel_at_period_end")))


def _on_subscription_deleted(sub: dict):
    sync_subscription_from_provider(sub.get("id", ""), status=SubscriptionStatus.CANCELED)


def _on_invoice_failed(invoice: dict):
    sub_id = (invoice.get("subscription") or "")
    if sub_id:
        sync_subscription_from_provider(sub_id, status=SubscriptionStatus.PAST_DUE)


def _on_invoice_paid(invoice: dict):
    # Record successful recurring payment.
    amount = invoice.get("amount_paid", 0)
    currency = (invoice.get("currency") or "usd").upper()
    sub_id = invoice.get("subscription") or ""
    sub = Subscription.objects.select_related("plan", "user").filter(provider_subscription_id=sub_id).first()
    if not sub:
        return
    Payment.objects.create(
        user=sub.user, subscription=sub, provider="stripe",
        provider_payment_id=invoice.get("payment_intent") or invoice.get("id", ""),
        amount_cents=amount, currency=currency,
        status=PaymentStatus.SUCCEEDED, paid_at=timezone.now(),
        description="Subscription renewal",
    )

    # Initial checkout activation already grants the first allowance. Only
    # subscription-cycle invoices represent a new monthly coin period.
    if invoice.get("billing_reason") != "subscription_cycle":
        return

    period_start_ts = invoice.get("period_start")
    period_end_ts = invoice.get("period_end")
    if not period_start_ts:
        for line in (invoice.get("lines") or {}).get("data", []):
            period = line.get("period") or {}
            if period.get("start"):
                period_start_ts = period["start"]
                period_end_ts = period_end_ts or period.get("end")
                break
    if not period_start_ts:
        logger.warning("Subscription renewal invoice %s has no period start; coin allowance deferred", invoice.get("id"))
        return

    activate_subscription(
        user=sub.user,
        plan=sub.plan,
        provider=sub.provider or "stripe",
        provider_subscription_id=sub.provider_subscription_id,
        provider_customer_id=sub.provider_customer_id,
        period_start=datetime.fromtimestamp(period_start_ts, tz=dt_timezone.utc),
        period_end=(
            datetime.fromtimestamp(period_end_ts, tz=dt_timezone.utc)
            if period_end_ts else None
        ),
    )


def _on_charge_refunded(charge: dict):
    payment_intent = charge.get("payment_intent")
    amount_refunded = charge.get("amount_refunded", 0)
    if not payment_intent:
        return
    payment = Payment.objects.filter(provider_payment_id=payment_intent).first()
    if not payment:
        return
    payment.status = PaymentStatus.REFUNDED if amount_refunded >= payment.amount_cents else PaymentStatus.PARTIALLY_REFUNDED
    payment.save(update_fields=["status"])


def _gosente_refund_id(payment: Payment, refund: Refund) -> str:
    """Disburse a mobile-money refund through GosentePay's withdrawal API."""
    from integrations import gosente

    phone = (payment.metadata_safe or {}).get("phone") or getattr(payment.user, "phone", "")
    if not phone:
        raise ValidationError({"phone": "No mobile-money number is stored for this payment."})
    try:
        normalized_phone = gosente.normalize_ug_phone(phone)
    except gosente.GosenteError as exc:
        raise ValidationError({"phone": str(exc)}) from exc

    amount_ugx = refund.amount_cents // 100
    if amount_ugx < gosente.MIN_AMOUNT_UGX:
        raise ValidationError({"amount_cents": "The minimum mobile-money withdrawal is UGX 500."})
    result = gosente.request_withdrawal(
        phone=normalized_phone,
        amount_ugx=amount_ugx,
        email=payment.user.email,
        reason=refund.reason or "Real Connect refund",
        ref=f"rf-{refund.id.hex}",
    )
    return str(
        result.get("gateway_reference")
        or result.get("reference")
        or result.get("transaction_id")
        or f"refund-{refund.id.hex}"
    )[:120]


def request_refund(*, payment: Payment, amount_cents: int | None, reason: str, actor):
    """Staff-initiated refund; verifies with the original provider, then records."""
    from integrations.gosente import GosenteError
    from integrations.payments import PaymentNotConfigured, create_refund

    if payment.status != PaymentStatus.SUCCEEDED:
        raise ValidationError({"payment": "Only succeeded payments can be refunded."})
    if amount_cents and amount_cents > payment.amount_cents:
        raise ValidationError({"amount_cents": "Refund exceeds payment amount."})

    refund = Refund.objects.create(
        payment=payment, amount_cents=amount_cents or payment.amount_cents,
        currency=payment.currency, reason=reason, processed_by=actor,
    )
    try:
        if payment.provider == "gosente":
            refund.provider_refund_id = _gosente_refund_id(payment, refund)
        else:
            provider_refund = create_refund(
                payment.provider_payment_id or payment.provider_checkout_id,
                amount_cents=amount_cents, reason=reason,
            )
            refund.provider_refund_id = getattr(provider_refund, "id", "")
        refund.status = RefundStatus.SUCCEEDED
        payment.status = PaymentStatus.REFUNDED if (amount_cents or payment.amount_cents) >= payment.amount_cents else PaymentStatus.PARTIALLY_REFUNDED
        payment.save(update_fields=["status"])
    except (PaymentNotConfigured, GosenteError) as exc:
        refund.status = RefundStatus.FAILED
        refund.save()
        raise ValidationError({"detail": str(exc)}) from exc
    refund.save()

    # Coin purchases: claw back the credited coins (proportional for partial
    # refunds). Spent coins can't go negative — log for finance review.
    metadata = payment.metadata_safe or {}
    if metadata.get("package_id"):
        try:
            from apps.wallet.models import PointPackage
            from apps.wallet import services as wallet_services

            package = PointPackage.objects.filter(pk=metadata["package_id"]).first()
            if package:
                refund_share = refund.amount_cents / payment.amount_cents if payment.amount_cents else 1
                coins = round(package.total_coins * refund_share)
                try:
                    wallet_services.clawback_purchase_coins(
                        user=payment.user,
                        coins=coins,
                        payment=payment,
                        idempotency_key=f"clawback:{payment.pk}:{refund.pk}",
                        description=f"Coins clawed back for refund {refund.pk}",
                    )
                except wallet_services.InsufficientBalance:
                    logger.warning(
                        "Coin clawback for payment %s fell short of spendable balance",
                        payment.pk,
                    )
        except Exception:
            logger.exception("Coin clawback failed for payment %s", payment.pk)
    return refund
