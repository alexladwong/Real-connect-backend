"""Wallet services — all balance mutations happen here, atomically."""
import logging

from django.db import transaction

from apps.wallet.models import (
    ActionCost,
    TransactionStatus,
    TransactionType,
    Wallet,
    WalletConfig,
    WalletTransaction,
)

logger = logging.getLogger(__name__)


class InsufficientBalance(Exception):
    def __init__(self, balance: int, required: int):
        super().__init__(f"Insufficient balance: have {balance}, need {required}.")
        self.balance = balance
        self.required = required


def get_or_create_wallet(user) -> Wallet:
    wallet, _ = Wallet.objects.get_or_create(user=user)
    return wallet


def balance_for(user) -> int:
    wallet = Wallet.objects.filter(user=user).first()
    return wallet.balance if wallet else 0


@transaction.atomic
def _apply(wallet: Wallet, *, amount: int, tx_type: str, idempotency_key: str,
           reference: str = "", description: str = "", actor=None,
           metadata_safe: dict | None = None) -> WalletTransaction | None:
    """Apply a signed balance delta. Returns None if the idempotency key was
    already consumed (safe retry)."""
    if WalletTransaction.objects.filter(idempotency_key=idempotency_key).exists():
        return None
    wallet = Wallet.objects.select_for_update().get(pk=wallet.pk)
    # Recheck after acquiring the wallet lock: concurrent retries may have
    # passed the first existence check before the other transaction committed.
    if WalletTransaction.objects.filter(idempotency_key=idempotency_key).exists():
        return None
    new_balance = wallet.balance + amount
    if new_balance < 0:
        raise InsufficientBalance(wallet.balance, -amount)
    wallet.balance = new_balance
    wallet.save(update_fields=["balance", "updated_at"])
    return WalletTransaction.objects.create(
        wallet=wallet,
        user=wallet.user,
        tx_type=tx_type,
        amount=amount,
        balance_after=new_balance,
        reference=reference,
        description=description,
        status=TransactionStatus.COMPLETED,
        idempotency_key=idempotency_key,
        actor=actor,
        metadata_safe=metadata_safe or {},
    )


def credit(*, user, amount: int, tx_type: str, idempotency_key: str,
           reference: str = "", description: str = "", actor=None,
           metadata_safe: dict | None = None) -> WalletTransaction | None:
    if amount <= 0:
        raise ValueError("Credit amount must be positive.")
    wallet = get_or_create_wallet(user)
    return _apply(
        wallet, amount=amount, tx_type=tx_type, idempotency_key=idempotency_key,
        reference=reference, description=description, actor=actor,
        metadata_safe=metadata_safe,
    )


def award_registration_reward(user, *, amount: int | None = None) -> WalletTransaction | None:
    """Grant welcome points once when an account is registered."""
    cfg = WalletConfig.get()
    reward = cfg.welcome_points if amount is None else amount
    if reward <= 0:
        return None
    return credit(
        user=user,
        amount=reward,
        tx_type=TransactionType.WELCOME_GRANT,
        idempotency_key=f"registration_reward:{user.pk}",
        description="Welcome points for registering on Real-Connect",
        metadata_safe={"reward_coins": reward},
    )


def spend(*, user, action_key: str, idempotency_key: str,
          reference: str = "", description: str = "",
          actor=None, metadata_safe: dict | None = None) -> tuple[WalletTransaction | None, int]:
    """Debit points for a configured action. A stable idempotency key is mandatory."""
    key = str(idempotency_key or "").strip()
    if not key or len(key) > 160:
        raise ValueError("A stable idempotency key of 1–160 characters is required.")
    cost_obj = ActionCost.objects.filter(key=action_key, is_active=True).first()
    if not cost_obj:
        raise ValueError(f"Unknown or inactive action: {action_key}")
    if cost_obj.cost_points < 1:
        raise ValueError(f"Action has an invalid coin cost: {action_key}")
    wallet = get_or_create_wallet(user)
    tx = _apply(
        wallet, amount=-cost_obj.cost_points, tx_type=TransactionType.SPEND,
        idempotency_key=key, reference=reference,
        description=description or f"{cost_obj.label} ({cost_obj.cost_points} pts)",
        actor=actor, metadata_safe={"action": action_key, "cost": cost_obj.cost_points, **(metadata_safe or {})},
    )
    return tx, cost_obj.cost_points


def reverse(*, user, reference: str, idempotency_key: str, amount: int,
            description: str = "", actor=None) -> WalletTransaction | None:
    """Credit back a prior spend/purchase (refund). Never deletes history."""
    if amount <= 0:
        raise ValueError("Reversal amount must be positive.")
    return credit(
        user=user, amount=amount, tx_type=TransactionType.REVERSAL,
        idempotency_key=idempotency_key, reference=reference,
        description=description, actor=actor,
    )


def credit_purchase(*, user, package, payment, idempotency_key: str) -> WalletTransaction | None:
    """Credit coins for a succeeded payment. Called only from verified
    payment paths (webhook/service), never from the client."""
    total = package.total_coins
    return credit(
        user=user,
        amount=total,
        tx_type=TransactionType.PURCHASE,
        idempotency_key=idempotency_key,
        reference=str(payment.pk),
        description=f"{package.name} — {package.total_coins} coins",
        metadata_safe={
            "package_id": str(package.pk),
            "coins": package.coins,
            "bonus_coins": package.bonus_coins,
            "payment_id": str(payment.pk),
            "provider": payment.provider,
        },
    )


def fulfill_points_payment(payment) -> WalletTransaction | None:
    """Credit the wallet for a succeeded points purchase. Idempotent — safe
    to call from webhook retries and status polling."""
    from apps.payments.models import PaymentStatus
    from apps.wallet.models import PointPackage

    if payment.status != PaymentStatus.SUCCEEDED:
        return None
    metadata = payment.metadata_safe or {}
    if metadata.get("purpose") != "points_purchase":
        return None
    package = PointPackage.objects.filter(id=metadata.get("package_id")).first()
    if package is None:
        logger.error("Points payment %s references missing package %s", payment.pk, metadata.get("package_id"))
        return None
    return credit_purchase(
        user=payment.user,
        package=package,
        payment=payment,
        idempotency_key=f"purchase:{payment.pk}",
    )


def create_points_checkout(user, package, currency: str, phone: str = ""):
    """Start a coin purchase. USD → Stripe one-off payment; UGX → GosentePay
    mobile-money deposit. Returns the pending Payment."""
    import uuid

    from django.conf import settings as dj_settings
    from rest_framework.exceptions import ValidationError

    from apps.payments.models import Payment, PaymentStatus
    from integrations import gosente
    from integrations.payments import PaymentNotConfigured, create_payment_link

    currency = (currency or "").upper()
    metadata = {
        "purpose": "points_purchase",
        "package_id": str(package.pk),
        "package_name": package.name,
        "coins": package.total_coins,
    }

    if currency == "USD":
        if not package.price_usd_cents:
            raise ValidationError({"package": "This package is not available in USD."})
        ref = f"rc-coins-{uuid.uuid4().hex}"
        payment = Payment.objects.create(
            user=user,
            provider="stripe",
            provider_checkout_id=ref,
            amount_cents=package.price_usd_cents,
            currency="USD",
            status=PaymentStatus.PENDING,
            description=f"{package.name} — {package.total_coins} coins",
            metadata_safe=metadata,
        )
        try:
            session = create_payment_link(
                amount_cents=package.price_usd_cents,
                currency="usd",
                description=f"{package.name} — {package.total_coins} Real-Connect coins",
                success_url=f"{dj_settings.FRONTEND_URL}/app/wallet?purchase=success",
                cancel_url=f"{dj_settings.FRONTEND_URL}/app/wallet?purchase=cancel",
                client_reference_id=str(user.pk),
                metadata={**metadata, "payment_id": str(payment.pk)},
            )
        except PaymentNotConfigured as exc:
            payment.status = PaymentStatus.FAILED
            payment.save(update_fields=["status", "updated_at"])
            raise ValidationError({"detail": str(exc)}) from exc
        payment.provider_checkout_id = session.id
        payment.provider_payment_id = getattr(session, "payment_intent", "") or ""
        payment.save(update_fields=["provider_checkout_id", "provider_payment_id", "updated_at"])
        return payment, session.url

    if currency == "UGX":
        if not package.price_ugx:
            raise ValidationError({"package": "This package is not available in UGX."})
        if not gosente.is_configured():
            raise ValidationError({"detail": "Mobile money payments are not configured yet."})
        try:
            normalized_phone = gosente.normalize_ug_phone(phone)
        except gosente.GosenteError as exc:
            raise ValidationError({"phone": str(exc)})
        ref = f"rc-coins-{uuid.uuid4().hex}"
        payment = Payment.objects.create(
            user=user,
            provider="gosente",
            provider_checkout_id=ref,
            amount_cents=package.price_ugx * 100,
            currency="UGX",
            status=PaymentStatus.PENDING,
            description=f"{package.name} — {package.total_coins} coins",
            metadata_safe={**metadata, "phone": normalized_phone},
        )
        try:
            result = gosente.request_deposit(
                phone=normalized_phone,
                amount_ugx=package.price_ugx,
                email=user.email,
                ref=ref,
                callback=f"{dj_settings.API_BASE_URL.rstrip('/')}/api/v1/payments/gosente/webhook/",
            )
        except gosente.GosenteError as exc:
            payment.status = PaymentStatus.FAILED
            payment.save(update_fields=["status", "updated_at"])
            raise ValidationError({"detail": str(exc)}) from exc
        payment.provider_payment_id = str(
            result.get("gateway_reference") or result.get("transaction_id") or ""
        )[:120]
        payment.save(update_fields=["provider_payment_id", "updated_at"])
        return payment, None

    raise ValidationError({"currency": "Unsupported currency. Use USD or UGX."})


def adjust(*, user, amount: int, reason: str, actor=None,
           idempotency_key: str | None = None) -> WalletTransaction:
    """Staff manual adjustment — positive credits, negative debits.
    Goes through the same atomic ledger path; never deletes history."""
    if amount == 0:
        raise ValueError("Adjustment amount cannot be zero.")
    if not reason or not reason.strip():
        raise ValueError("A reason is required for wallet adjustments.")
    wallet = get_or_create_wallet(user)
    key = str(idempotency_key or "").strip()
    if not key or len(key) > 160:
        raise ValueError("A stable adjustment idempotency key of 1–160 characters is required.")
    clean_reason = reason.strip()[:300]
    existing = WalletTransaction.objects.filter(idempotency_key=key).first()
    if existing:
        if (
            existing.user_id == user.pk
            and existing.tx_type == TransactionType.ADMIN_ADJUSTMENT
            and existing.amount == amount
            and (existing.metadata_safe or {}).get("reason") == clean_reason
            and existing.actor_id == (actor.pk if actor else None)
        ):
            return existing
        raise ValueError("Adjustment reference has already been used for a different operation.")
    tx = _apply(
        wallet,
        amount=amount,
        tx_type=TransactionType.ADMIN_ADJUSTMENT,
        idempotency_key=key,
        reference=f"staff:{actor.pk if actor else 'system'}",
        description=f"Staff adjustment: {clean_reason[:180]}",
        actor=actor,
        metadata_safe={"reason": clean_reason, "staff_actor": str(actor.pk) if actor else ""},
    )
    if tx is None:
        existing = WalletTransaction.objects.filter(idempotency_key=key).first()
        if (
            existing
            and existing.user_id == user.pk
            and existing.tx_type == TransactionType.ADMIN_ADJUSTMENT
            and existing.amount == amount
            and (existing.metadata_safe or {}).get("reason") == clean_reason
            and existing.actor_id == (actor.pk if actor else None)
        ):
            return existing
        raise ValueError("Adjustment reference has already been used for a different operation.")
    return tx


def clawback_purchase_coins(*, user, coins: int, payment, idempotency_key: str,
                            description: str = "") -> WalletTransaction | None:
    """Debit coins credited by a refunded purchase. If the member already spent
    them, raises InsufficientBalance — the refund still stands, the shortfall
    is logged for finance review."""
    if coins <= 0:
        return None
    wallet = get_or_create_wallet(user)
    return _apply(
        wallet,
        amount=-coins,
        tx_type=TransactionType.CLAWBACK,
        idempotency_key=idempotency_key,
        reference=str(payment.pk),
        description=description or f"Clawback for refunded purchase {payment.pk}",
        metadata_safe={"payment_id": str(payment.pk), "coins": coins},
    )
