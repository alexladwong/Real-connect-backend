"""Subscriptions and payments tests."""

import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.audit.models import StaffRoleAssignment
from apps.payments import services as payment_services
from apps.payments.models import Payment, PaymentEvent, PaymentStatus
from apps.subscriptions.models import MembershipPlan, Subscription
from apps.subscriptions import services as sub_services

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_user(email, staff_roles=None):
    user = User.objects.create_user(
        email=email, password=PASSWORD, status=AccountStatus.ACTIVE, date_of_birth="1995-01-01",
        is_staff_user=bool(staff_roles),
    )
    for role in staff_roles or []:
        StaffRoleAssignment.objects.create(user=user, role=role)
    return user


def authed(email):
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client


def test_plans_seeded():
    assert MembershipPlan.objects.filter(tier="free").exists()
    assert MembershipPlan.objects.filter(tier="premium").exists()
    assert MembershipPlan.objects.filter(tier="elite").exists()


def test_plan_list_is_public_and_has_labels():
    client = APIClient()
    resp = client.get("/api/v1/subscriptions/plans/")
    assert resp.status_code == 200
    plans = resp.json()["data"]["plans"]
    assert len(plans) == 3
    premium = next(plan for plan in plans if plan["tier"] == "premium")
    labels = {entitlement["label"] for entitlement in premium["entitlements"]}
    assert all(labels)
    assert "Additional daily likes" in labels


def test_plan_list_and_entitlements():
    make_user("sub@example.com")
    client = authed("sub@example.com")
    resp = client.get("/api/v1/subscriptions/plans/")
    assert resp.status_code == 200
    plans = resp.json()["data"]["plans"]
    assert len(plans) == 3

    resp = client.get("/api/v1/subscriptions/entitlements/")
    ents = resp.json()["data"]["entitlements"]
    assert ents["advanced_discovery"]["enabled"] is False  # free tier


def test_checkout_requires_stripe_config(settings):
    settings.STRIPE_SECRET_KEY = ""
    settings.STRIPE_WEBHOOK_SECRET = ""
    make_user("pay@example.com")
    client = authed("pay@example.com")
    plan = MembershipPlan.objects.get(tier="premium")
    resp = client.post("/api/v1/subscriptions/checkout/", {"plan_id": str(plan.id)}, format="json")
    # No Stripe keys → 400
    assert resp.status_code == 400


def test_payment_methods_public(settings):
    settings.GOSENTE_API_KEY = "test-key"
    settings.GOSENTE_SECRET_KEY = "test-secret"
    settings.STRIPE_SECRET_KEY = ""
    settings.STRIPE_WEBHOOK_SECRET = ""
    client = APIClient()
    resp = client.get("/api/v1/payments/methods/")
    assert resp.status_code == 200
    methods = {method["id"]: method for method in resp.json()["data"]["methods"]}
    assert methods["gosente"]["enabled"] is True
    assert methods["gosente"]["currency"] == "UGX"
    assert methods["stripe"]["enabled"] is False


def test_gosente_checkout_creates_pending_payment(monkeypatch, settings):
    from apps.subscriptions.services import plan_price_ugx

    settings.GOSENTE_API_KEY = "test-key"
    settings.GOSENTE_SECRET_KEY = "test-secret"
    make_user("momo@example.com")
    client = authed("momo@example.com")
    plan = MembershipPlan.objects.get(tier="premium")
    expected_ugx = plan_price_ugx(plan)
    call = {}

    def fake_deposit(**kwargs):
        call.update(kwargs)
        return {
            "status": "success",
            "message": "Payment prompt sent",
            "gateway_reference": "gw-momo-1",
            "channel": "Mtn",
        }

    monkeypatch.setattr("integrations.gosente.request_deposit", fake_deposit)
    resp = client.post(
        "/api/v1/subscriptions/checkout/",
        {"plan_id": str(plan.id), "provider": "gosente", "phone": "0770000000"},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    data = resp.json()["data"]
    assert data["provider"] == "gosente"
    assert data["amount_ugx"] == expected_ugx
    payment = Payment.objects.get(id=data["payment_id"])
    assert payment.provider == "gosente"
    assert payment.currency == "UGX"
    assert payment.amount_cents == expected_ugx * 100
    assert payment.status == PaymentStatus.PENDING
    assert call["phone"] == "256770000000"
    assert call["amount_ugx"] == expected_ugx
    assert call["ref"] == payment.provider_checkout_id
    assert call["callback"].endswith("/api/v1/payments/gosente/webhook/")


@pytest.mark.django_db
def test_gosente_callback_activates_subscription(monkeypatch):
    user = make_user("momo-cb@example.com")
    plan = MembershipPlan.objects.get(tier="premium")
    ref = "rc-test-callback-1"
    payment = Payment.objects.create(
        user=user,
        provider="gosente",
        provider_checkout_id=ref,
        amount_cents=38000 * 100,
        currency="UGX",
        status=PaymentStatus.PENDING,
        metadata_safe={"plan_tier": "premium", "plan_id": str(plan.id), "phone": "256770000000"},
    )
    monkeypatch.setattr(
        "integrations.gosente.transaction_status",
        lambda ref: {
            "status": "success",
            "type": "deposit",
            "transaction_status": "successful",
            "amount": 38000,
            "credited": 38000,
        },
    )
    client = APIClient()
    resp = client.post(
        "/api/v1/payments/gosente/webhook/",
        {"ref": ref, "status": "successful", "amount": 38000},
        format="json",
    )
    assert resp.status_code == 200
    payment.refresh_from_db()
    assert payment.status == PaymentStatus.SUCCEEDED
    assert payment.paid_at is not None
    assert payment.subscription is not None
    assert payment.subscription.provider == "gosente"
    assert payment.subscription.plan.tier == "premium"


def test_gosente_refund_uses_withdrawal(monkeypatch):
    user = make_user("momo-refund@example.com")
    payment = Payment.objects.create(
        user=user,
        provider="gosente",
        provider_checkout_id="rc-refund-test",
        amount_cents=38000 * 100,
        currency="UGX",
        status=PaymentStatus.SUCCEEDED,
        metadata_safe={"phone": "256770000000"},
    )
    call = {}

    def fake_withdraw(**kwargs):
        call.update(kwargs)
        return {"status": "success", "gateway_reference": "wd-1"}

    monkeypatch.setattr("integrations.gosente.request_withdrawal", fake_withdraw)
    refund = payment_services.request_refund(
        payment=payment, amount_cents=None, reason="Goodwill refund", actor=user,
    )
    assert refund.status == "succeeded"
    assert refund.provider_refund_id == "wd-1"
    assert call["phone"] == "256770000000"
    assert call["amount_ugx"] == 38000
    payment.refresh_from_db()
    assert payment.status == PaymentStatus.REFUNDED


def test_webhook_idempotent_processing():
    user = make_user("wh@example.com")
    plan = MembershipPlan.objects.get(tier="premium")
    event = {
        "id": "evt_test_123",
        "type": "checkout.session.completed",
        "data": {"object": {
            "id": "cs_test_1",
            "payment_status": "paid",
            "client_reference_id": str(user.id),
            "metadata": {"plan_tier": "premium", "user_id": str(user.id)},
            "subscription": "sub_stripe_1",
        }},
    }
    assert payment_services.process_webhook_event(event) is True
    assert Subscription.objects.filter(user=user, plan=plan).exists()
    # duplicate delivery is a no-op
    assert payment_services.process_webhook_event(event) is True
    assert PaymentEvent.objects.filter(event_id="evt_test_123", processed=True).count() == 1
    assert Subscription.objects.filter(user=user).count() == 1


def test_subscription_cancel():
    user = make_user("cancel@example.com")
    plan = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=user, plan=plan, provider="stripe")
    client = authed("cancel@example.com")
    resp = client.post("/api/v1/subscriptions/cancel/")
    assert resp.status_code == 200
    sub = Subscription.objects.get(user=user)
    assert sub.cancel_at_period_end is True


def test_entitlement_after_activation():
    user = make_user("elite@example.com")
    plan = MembershipPlan.objects.get(tier="elite")
    sub_services.activate_subscription(user=user, plan=plan, provider="stripe")
    has, value = sub_services.user_has_entitlement(user, "travel_discovery")
    assert has is True
    client = authed("elite@example.com")
    resp = client.get("/api/v1/subscriptions/entitlements/")
    assert resp.json()["data"]["entitlements"]["travel_discovery"]["enabled"] is True


def test_refund_requires_finance_role():
    user = make_user("rf@example.com")
    payment = Payment.objects.create(
        user=user, amount_cents=1000, currency="USD",
        status=PaymentStatus.SUCCEEDED, provider_payment_id="pi_123",
    )
    client = authed("rf@example.com")
    resp = client.post("/api/v1/payments/refunds/", {
        "payment_id": str(payment.id), "reason": "test",
    }, format="json")
    assert resp.status_code == 403


def test_payment_history_own_only():
    user = make_user("hist@example.com")
    Payment.objects.create(user=user, amount_cents=500, currency="USD", status=PaymentStatus.SUCCEEDED)
    other = make_user("other@example.com")
    Payment.objects.create(user=other, amount_cents=700, currency="USD", status=PaymentStatus.SUCCEEDED)
    client = authed("hist@example.com")
    resp = client.get("/api/v1/payments/history/")
    payments = resp.json()["data"]["payments"]
    assert len(payments) == 1
    assert payments[0]["amount_cents"] == 500


def test_webhook_signature_rejects_bad():
    client = APIClient()
    resp = client.post("/api/v1/payments/webhook/", {"id": "evt_x"}, format="json",
                       HTTP_STRIPE_SIGNATURE="bad")
    assert resp.status_code == 400
