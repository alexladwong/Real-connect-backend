"""Payment provider adapters. Stripe implementation; env-gated."""
import logging

import stripe
from django.conf import settings

logger = logging.getLogger(__name__)


class PaymentNotConfigured(Exception):
    pass


def _client():
    if not settings.STRIPE_SECRET_KEY:
        raise PaymentNotConfigured("STRIPE_SECRET_KEY not set")
    stripe.api_key = settings.STRIPE_SECRET_KEY
    return stripe


def create_checkout_session(*, customer_email: str, success_url: str, cancel_url: str,
                            client_reference_id: str, metadata: dict | None = None,
                            price_id: str = "", unit_amount_cents: int = 0,
                            currency: str = "usd", billing_cycle: str = "monthly",
                            product_name: str = "Membership"):
    """Create a Stripe Checkout subscription session.

    Uses a configured Stripe price when one exists, otherwise builds an inline
    recurring price from the membership plan so card checkout only needs the
    Stripe account keys.
    """
    s = _client()
    if price_id:
        line_items = [{"price": price_id, "quantity": 1}]
    else:
        if unit_amount_cents <= 0:
            raise PaymentNotConfigured("No Stripe price configured for this plan")
        interval = "year" if billing_cycle == "yearly" else "month"
        line_items = [{
            "price_data": {
                "currency": currency.lower(),
                "unit_amount": unit_amount_cents,
                "recurring": {"interval": interval},
                "product_data": {"name": product_name},
            },
            "quantity": 1,
        }]
    return s.checkout.Session.create(
        mode="subscription",
        customer_email=customer_email,
        line_items=line_items,
        success_url=success_url,
        cancel_url=cancel_url,
        client_reference_id=client_reference_id,
        metadata=metadata or {},
        subscription_data={"metadata": metadata or {}},
    )


def create_payment_link(*, amount_cents: int, currency: str, description: str,
                        success_url: str, cancel_url: str, client_reference_id: str,
                        metadata: dict | None = None):
    """One-off payment (e.g. non-subscription purchase)."""
    s = _client()
    return s.checkout.Session.create(
        mode="payment",
        line_items=[{
            "price_data": {
                "currency": currency.lower(),
                "unit_amount": amount_cents,
                "product_data": {"name": description},
            },
            "quantity": 1,
        }],
        success_url=success_url,
        cancel_url=cancel_url,
        client_reference_id=client_reference_id,
        metadata=metadata or {},
    )


def construct_webhook_event(payload: bytes, signature: str):
    s = _client()
    if not settings.STRIPE_WEBHOOK_SECRET:
        raise PaymentNotConfigured("STRIPE_WEBHOOK_SECRET not set")
    return s.Webhook.construct_event(payload, signature, settings.STRIPE_WEBHOOK_SECRET)


def create_refund(payment_intent_id: str, amount_cents: int | None = None, reason: str = ""):
    s = _client()
    kwargs = {"payment_intent": payment_intent_id}
    if amount_cents:
        kwargs["amount"] = amount_cents
    if reason:
        kwargs["reason"] = reason if reason in ("duplicate", "fraudulent", "requested_by_customer") else "requested_by_customer"
    return s.Refund.create(**kwargs)


def cancel_subscription_at_period_end(subscription_id: str):
    """Ask the provider to cancel at period end. Returns provider object."""
    s = _client()
    return s.Subscription.modify(subscription_id, cancel_at_period_end=True)


def retrieve_subscription(subscription_id: str):
    s = _client()
    return s.Subscription.retrieve(subscription_id)
