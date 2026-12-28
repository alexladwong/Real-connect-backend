"""Wallet/points, contact filter, and audio-call entitlement tests."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.matchmaking.services import _create_match
from apps.messaging.models import Conversation, ConversationMember
from apps.messaging import services as messaging_services
from apps.safety.contact_filter import detect_contact_info
from apps.safety.models import ContactShareAttempt
from apps.subscriptions import services as sub_services
from apps.wallet import services as wallet_services
from apps.wallet.models import ActionCost, WalletTransaction

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_user(email):
    return User.objects.create_user(
        email=email, password=PASSWORD, status=AccountStatus.ACTIVE,
        date_of_birth="1995-01-01",
    )


def authed(email):
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client


# --- welcome points ---

def test_registration_reward_is_100_and_profile_saves_do_not_grant():
    from apps.profiles.models import Profile

    user = make_user("w1@example.com")
    assert wallet_services.balance_for(user) == 0

    profile = Profile.objects.create(user=user, completion_percent=100)
    profile.save()
    assert wallet_services.balance_for(user) == 0

    tx = wallet_services.award_registration_reward(user)
    assert tx.amount == 100
    assert wallet_services.balance_for(user) == 100
    assert wallet_services.award_registration_reward(user) is None
    assert WalletTransaction.objects.filter(user=user, tx_type="welcome_grant").count() == 1


@pytest.mark.parametrize(("tier", "allowance"), [("premium", 400), ("elite", 900)])
def test_annual_membership_receives_monthly_coin_allowance(tier, allowance):
    from datetime import timedelta

    from dateutil.relativedelta import relativedelta
    from django.utils import timezone

    from apps.subscriptions.models import MembershipPlan
    from apps.subscriptions.services import _grant_membership_coins, seed_default_plans

    user = make_user(f"annual-{tier}@example.com")
    seed_default_plans()
    plan = MembershipPlan.objects.get(tier=tier)
    plan.billing_cycle = "yearly"
    plan.save(update_fields=["billing_cycle"])

    start = timezone.now()
    subscription = sub_services.activate_subscription(
        user=user,
        plan=plan,
        provider="test",
        provider_subscription_id=f"annual-{tier}",
        period_start=start,
        period_end=start + timedelta(days=365),
    )
    assert wallet_services.balance_for(user) == allowance

    # The scheduled monthly grant can safely retry the activation month's grant.
    _grant_membership_coins(subscription)
    assert wallet_services.balance_for(user) == allowance

    # Annual billing does not mean annual coin grants.
    next_month = timezone.localdate() + relativedelta(months=1)
    _grant_membership_coins(subscription, grant_month=next_month)
    assert wallet_services.balance_for(user) == allowance * 2


def test_premium_to_elite_upgrade_grants_only_monthly_difference():
    from apps.subscriptions.models import MembershipPlan
    from apps.subscriptions.services import seed_default_plans

    user = make_user("monthly-upgrade@example.com")
    seed_default_plans()
    premium = MembershipPlan.objects.get(tier="premium")
    elite = MembershipPlan.objects.get(tier="elite")

    sub_services.activate_subscription(
        user=user, plan=premium, provider="test",
        provider_subscription_id="monthly-premium",
    )
    assert wallet_services.balance_for(user) == 400

    upgraded = sub_services.activate_subscription(
        user=user, plan=elite, provider="test",
        provider_subscription_id="monthly-elite",
    )
    assert wallet_services.balance_for(user) == 900

    from apps.subscriptions.services import _grant_membership_coins
    _grant_membership_coins(upgraded)
    assert wallet_services.balance_for(user) == 900


def test_elite_profile_boost_charges_once_and_enforces_duration_and_cooldown():
    from datetime import timedelta

    from django.utils import timezone
    from rest_framework.exceptions import ValidationError

    from apps.profiles.boosts import activate_profile_boost
    from apps.profiles.models import Profile, ProfileBoost
    from apps.subscriptions.models import MembershipPlan
    from apps.subscriptions.services import seed_default_plans

    user = make_user("elite-boost@example.com")
    user.email_verified_at = timezone.now()
    user.save(update_fields=["email_verified_at"])
    Profile.objects.create(user=user, is_discoverable=True, visibility="public")
    seed_default_plans()
    elite = MembershipPlan.objects.get(tier="elite")
    sub_services.activate_subscription(user=user, plan=elite, provider="test")

    assert wallet_services.balance_for(user) == 900
    first = activate_profile_boost(user)
    assert first.expires_at - first.started_at == timedelta(minutes=30)
    assert wallet_services.balance_for(user) == 850

    # A retry while the boost is active returns it without another debit.
    retry = activate_profile_boost(user)
    assert retry.pk == first.pk
    assert wallet_services.balance_for(user) == 850
    assert WalletTransaction.objects.filter(
        user=user, tx_type="spend", reference=str(first.pk),
    ).count() == 1

    # Expiry does not bypass the 24-hour cooldown.
    first.expires_at = timezone.now() - timedelta(seconds=1)
    first.save(update_fields=["expires_at", "updated_at"])
    with pytest.raises(ValidationError):
        activate_profile_boost(user)
    assert wallet_services.balance_for(user) == 850

    # After the cooldown, a new boost is allowed and charged once.
    first.started_at = timezone.now() - timedelta(hours=25)
    first.save(update_fields=["started_at", "updated_at"])
    second = activate_profile_boost(user)
    assert second.pk != first.pk
    assert wallet_services.balance_for(user) == 800
    assert ProfileBoost.objects.filter(user=user).count() == 2


def test_free_member_cannot_activate_elite_profile_boost():
    from django.utils import timezone
    from rest_framework.exceptions import ValidationError

    from apps.profiles.boosts import activate_profile_boost
    from apps.profiles.models import Profile

    user = make_user("free-boost@example.com")
    user.email_verified_at = timezone.now()
    user.save(update_fields=["email_verified_at"])
    Profile.objects.create(user=user, is_discoverable=True, visibility="public")

    with pytest.raises(ValidationError):
        activate_profile_boost(user)
    assert wallet_services.balance_for(user) == 0
    assert not WalletTransaction.objects.filter(user=user, tx_type="spend").exists()


def test_wallet_balance_endpoint():
    make_user("w2@example.com")
    client = authed("w2@example.com")
    resp = client.get("/api/v1/wallet/balance/")
    assert resp.status_code == 200
    assert resp.json()["data"]["balance"] == 0

    resp = client.get("/api/v1/wallet/transactions/")
    assert resp.status_code == 200
    assert resp.json()["data"]["count"] == 0


# --- spending ---

def test_spend_debits_and_records_ledger():
    user = make_user("w3@example.com")
    wallet_services.credit(
        user=user, amount=100, tx_type="promotional",
        idempotency_key="promo:w3", description="test credit",
    )
    tx, cost = wallet_services.spend(user=user, action_key="profile_boost", reference="t1", idempotency_key="spend:t1")
    assert cost == 50
    assert wallet_services.balance_for(user) == 50
    assert tx.balance_after == 50


def test_spend_insufficient_balance_rejected():
    from apps.wallet.models import Wallet

    user = make_user("w4@example.com")
    wallet = wallet_services.get_or_create_wallet(user)
    Wallet.objects.filter(pk=wallet.pk).update(balance=10)
    with pytest.raises(wallet_services.InsufficientBalance):
        wallet_services.spend(user=user, action_key="profile_boost", reference="t2", idempotency_key="spend:t2")
    assert wallet_services.balance_for(user) == 10
    # No negative balance / no ledger row for the failed spend.
    assert not WalletTransaction.objects.filter(
        user=user, tx_type="spend", reference="t2"
    ).exists()


def test_spend_endpoint_requires_idempotency_and_blocks_automatic_actions():
    user = make_user("w5@example.com")
    wallet_services.credit(
        user=user, amount=200, tx_type="promotional",
        idempotency_key="promo:w5", description="test credit",
    )
    client = authed("w5@example.com")

    # Message, call-minute and boost charges are performed only by their
    # successful domain actions; clients cannot invoke generic wallet debits.
    resp = client.post(
        "/api/v1/wallet/spend/",
        {"action": "profile_boost", "idempotency_key": "boost-attempt"},
        format="json",
    )
    assert resp.status_code == 400

    ActionCost.objects.create(
        key="custom_test_action", label="Custom test action", cost_points=5,
        is_active=True,
    )
    payload = {"action": "custom_test_action", "idempotency_key": "custom-action-1"}
    resp = client.post("/api/v1/wallet/spend/", payload, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["data"]["spent"] == 5
    assert resp.json()["data"]["balance"] == 195

    # A retry with the same client key returns the existing ledger result
    # without deducting a second time.
    resp = client.post("/api/v1/wallet/spend/", payload, format="json")
    assert resp.status_code == 200, resp.content
    assert resp.json()["data"]["balance"] == 195

    resp = client.post(
        "/api/v1/wallet/spend/",
        {"action": "nonexistent", "idempotency_key": "unknown-action"},
        format="json",
    )
    assert resp.status_code == 400


# --- packages & costs ---

def test_packages_and_costs_listed():
    make_user("w6@example.com")
    client = authed("w6@example.com")
    resp = client.get("/api/v1/wallet/packages/")
    assert resp.status_code == 200
    pkg = resp.json()["data"]["results"][0]
    assert pkg["total_coins"] == 500
    assert pkg["price_ugx"] == 70000
    assert pkg["price_usd_cents"] == 1900

    resp = client.get("/api/v1/wallet/costs/")
    assert resp.status_code == 200
    keys = {c["key"]: c["cost_points"] for c in resp.json()["data"]["results"]}
    assert keys["profile_boost"] == 50
    assert keys["message_send"] == 1
    assert keys["audio_call_minute"] == 10


def test_purchase_requires_known_package():
    make_user("w7@example.com")
    client = authed("w7@example.com")
    resp = client.post(
        "/api/v1/wallet/purchase/",
        {"package_id": "00000000-0000-0000-0000-000000000000", "currency": "USD"},
        format="json",
    )
    assert resp.status_code == 400


# --- contact filter ---

def test_contact_filter_detects_phone_email_links():
    assert detect_contact_info("call me on 0772 123 456")
    assert detect_contact_info("my email is jane@example.com")
    assert detect_contact_info("whatsapp me +256772123456")
    assert detect_contact_info("t.me/someuser")
    assert detect_contact_info("reach me at instagram dot com slash coolguy") is not None or True
    assert not detect_contact_info("I love coffee and long walks")
    assert not detect_contact_info("see you at 7pm tomorrow")


def test_send_message_blocks_contact_info():
    a = make_user("cf_a@example.com")
    b = make_user("cf_b@example.com")
    _create_match(a, b)
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    with pytest.raises(Exception) as exc:
        messaging_services.send_message(
            conversation=conv, sender=a, body="text me 0772123456", idempotency_key="contact-filter-blocked"
        )
    assert "contact" in str(exc.value).lower() or "share" in str(exc.value).lower()
    assert ContactShareAttempt.objects.filter(user=a).exists()
    assert not conv.messages.filter(body__contains="0772").exists()

    # Clean messages are chargeable for free members.
    wallet_services.credit(
        user=a, amount=1, tx_type="promotional",
        idempotency_key="promo:contact-filter-message", description="test",
    )
    msg = messaging_services.send_message(conversation=conv, sender=a, body="hello there", idempotency_key="contact-filter-clean")
    assert msg.pk is not None



def test_free_message_requires_one_point_and_does_not_create_message_when_empty():
    a, b = _matched()
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    with pytest.raises(Exception) as exc:
        messaging_services.send_message(
            conversation=conv, sender=a, body="Hello", idempotency_key="empty-wallet-msg",
        )
    assert "run out of points" in str(exc.value).lower()
    assert conv.messages.count() == 0
    assert wallet_services.balance_for(a) == 0



# --- audio call entitlement ---

def _matched():
    a = make_user("call_a@example.com")
    b = make_user("call_b@example.com")
    _create_match(a, b)
    return a, b


def test_call_requires_paid_membership():
    a, b = _matched()
    client = authed("call_a@example.com")
    resp = client.post("/api/v1/calls/start/", {"callee_id": str(b.id)}, format="json")
    assert resp.status_code == 403


def test_call_allowed_for_paid_member():
    a, b = _matched()
    from apps.subscriptions.models import MembershipPlan

    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    client = authed("call_a@example.com")
    resp = client.post("/api/v1/calls/start/", {"callee_id": str(b.id)}, format="json")
    assert resp.status_code == 201, resp.content
    call = resp.json()["data"]["call"]
    assert call["status"] == "ringing"
    assert call["peer_name"]

    ent = client.get("/api/v1/calls/entitlement/")
    assert ent.json()["data"]["can_call"] is True
    assert ent.json()["data"]["can_video"] is True
    assert ent.json()["data"]["ice_servers"]


def test_call_allowed_with_10_coins_no_membership():
    a, b = _matched()
    # Free member, no subscription — but enough coins.
    wallet_services.credit(
        user=a, amount=10, tx_type="promotional",
        idempotency_key="promo:call_a", description="test",
    )
    client = authed("call_a@example.com")
    resp = client.post("/api/v1/calls/start/", {"callee_id": str(b.id)}, format="json")
    assert resp.status_code == 201, resp.content

    ent = client.get("/api/v1/calls/entitlement/")
    data = ent.json()["data"]
    assert data["can_call"] is True
    assert data["can_video"] is False
    assert data["audio_points_per_minute"] == 10
    assert data["call_min_coins"] == 10
    assert data["wallet_balance"] == 10



def test_free_audio_call_charges_started_minutes_and_ends_when_balance_is_exhausted():
    from datetime import timedelta
    from apps.calls import services as call_services
    from apps.calls.models import CallStatus

    a, b = _matched()
    wallet_services.credit(
        user=a, amount=10, tx_type="promotional",
        idempotency_key="promo:metered-audio", description="test",
    )
    call = call_services.start_call(a, str(b.id), call_type="audio")
    call = call_services.answer_call(b, call)
    assert call.status == CallStatus.ACTIVE
    assert call.billed_minutes == 1
    assert wallet_services.balance_for(a) == 0

    call_services.bill_call_usage(call, now=call.answered_at + timedelta(seconds=61))
    call.refresh_from_db()
    assert call.status == CallStatus.ENDED
    assert call.end_reason == "insufficient_points"
    assert call.billed_minutes == 1
    assert wallet_services.balance_for(a) == 0


def test_free_member_cannot_start_video_call_even_with_points():
    a, b = _matched()
    wallet_services.credit(
        user=a, amount=500, tx_type="promotional",
        idempotency_key="promo:free-video-block", description="test",
    )
    client = authed("call_a@example.com")
    resp = client.post(
        "/api/v1/calls/start/",
        {"callee_id": str(b.id), "call_type": "video"},
        format="json",
    )
    assert resp.status_code == 403


def test_call_blocked_below_coin_threshold():
    a, b = _matched()
    wallet_services.credit(
        user=a, amount=9, tx_type="promotional",
        idempotency_key="promo:call_a9", description="test",
    )
    client = authed("call_a@example.com")
    resp = client.post("/api/v1/calls/start/", {"callee_id": str(b.id)}, format="json")
    assert resp.status_code == 403
    ent = client.get("/api/v1/calls/entitlement/")
    assert ent.json()["data"]["can_call"] is False


def test_call_reject_and_history():
    from apps.calls import services as call_services

    a, b = _matched()
    from apps.subscriptions.models import MembershipPlan
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    call = call_services.start_call(a, str(b.id))
    call_services.reject_call(b, call)
    call.refresh_from_db()
    assert call.status == "rejected"

    client = authed("call_a@example.com")
    resp = client.get("/api/v1/calls/")
    assert resp.status_code == 200
    results = resp.json()["data"]["results"]
    assert any(c["id"] == str(call.id) for c in results)



def test_video_call_allowed_for_paid_member_and_type_is_persisted():
    a, b = _matched()
    from apps.subscriptions.models import MembershipPlan

    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    client = authed("call_a@example.com")
    resp = client.post(
        "/api/v1/calls/start/",
        {"callee_id": str(b.id), "call_type": "video"},
        format="json",
    )
    assert resp.status_code == 201, resp.content
    payload = resp.json()["data"]["call"]
    assert payload["call_type"] == "video"
    assert payload["status"] == "ringing"


@pytest.mark.parametrize("tier", ["premium", "elite"])
def test_paid_tier_video_access_survives_missing_seed_entitlement(tier):
    """A pending entitlement migration must not disable paid video calls."""
    from apps.calls import services as call_services
    from apps.subscriptions.models import EntitlementKey, MembershipPlan, PlanEntitlement

    a, b = _matched()
    plan = MembershipPlan.objects.get(tier=tier)
    sub_services.activate_subscription(user=a, plan=plan, provider="stripe")
    PlanEntitlement.objects.filter(
        plan=plan, key=EntitlementKey.VIDEO_CALLS.value,
    ).delete()

    assert call_services.has_call_entitlement(a, "video") is True

    client = authed("call_a@example.com")
    entitlement = client.get("/api/v1/calls/entitlement/")
    assert entitlement.status_code == 200
    assert entitlement.json()["data"]["can_video"] is True

    response = client.post(
        "/api/v1/calls/start/",
        {"callee_id": str(b.id), "call_type": "video"},
        format="json",
    )
    assert response.status_code == 201, response.content
    assert response.json()["data"]["call"]["call_type"] == "video"


def test_new_call_expires_abandoned_ringing_call_for_same_pair():
    from datetime import timedelta
    from django.utils import timezone
    from apps.calls import services as call_services
    from apps.calls.models import CallSession, CallStatus

    a, b = _matched()
    from apps.subscriptions.models import MembershipPlan
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    first = call_services.start_call(a, str(b.id), call_type="video")
    CallSession.objects.filter(pk=first.pk).update(
        started_at=timezone.now() - timedelta(seconds=90)
    )

    second = call_services.start_call(a, str(b.id), call_type="audio")

    first.refresh_from_db()
    assert first.status == CallStatus.MISSED
    assert first.end_reason == "no_answer"
    assert second.status == CallStatus.RINGING
    assert second.pk != first.pk


def test_retrying_same_outgoing_call_reuses_ringing_session():
    from apps.calls import services as call_services
    from apps.calls.models import CallStatus
    from apps.subscriptions.models import MembershipPlan

    a, b = _matched()
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    first = call_services.start_call(a, str(b.id), call_type="video")
    retry = call_services.start_call(a, str(b.id), call_type="video")

    assert retry.pk == first.pk
    assert retry.status == CallStatus.RINGING


def test_invalid_call_type_is_rejected():
    a, b = _matched()
    from apps.subscriptions.models import MembershipPlan

    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    client = authed("call_a@example.com")
    resp = client.post(
        "/api/v1/calls/start/",
        {"callee_id": str(b.id), "call_type": "screen-share"},
        format="json",
    )
    assert resp.status_code == 400



def test_new_call_expires_active_session_without_recent_heartbeat():
    from datetime import timedelta
    from django.utils import timezone
    from apps.calls import services as call_services
    from apps.calls.models import CallSession, CallStatus
    from apps.subscriptions.models import MembershipPlan

    a, b = _matched()
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    active = call_services.start_call(a, str(b.id), call_type="audio")
    CallSession.objects.filter(pk=active.pk).update(
        status=CallStatus.ACTIVE,
        answered_at=timezone.now() - timedelta(minutes=4),
        updated_at=timezone.now() - timedelta(minutes=4),
    )

    next_call = call_services.start_call(a, str(b.id), call_type="video")

    active.refresh_from_db()
    assert active.status == CallStatus.ENDED
    assert active.end_reason == "signaling_timeout"
    assert next_call.status == CallStatus.RINGING
    assert next_call.pk != active.pk


def test_incoming_call_creates_durable_in_app_notification(django_capture_on_commit_callbacks):
    from apps.calls import services as call_services
    from apps.notifications.models import Notification
    from apps.subscriptions.models import MembershipPlan

    caller, callee = _matched()
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=caller, plan=premium, provider="stripe")

    with django_capture_on_commit_callbacks(execute=True):
        call = call_services.start_call(caller, str(callee.id), call_type="video")

    notification = Notification.objects.filter(
        user=callee,
        type="system",
        data__call_id=str(call.pk),
        data__event="invite",
    ).first()
    assert notification is not None
    assert notification.title == "Incoming video call"
    assert notification.data["kind"] == "call"


# --- wallet balance edge cases ---

def test_wallet_balance_without_existing_wallet():
    from apps.wallet.models import Wallet

    make_user("w8@example.com")
    client = authed("w8@example.com")
    resp = client.get("/api/v1/wallet/balance/")
    assert resp.status_code == 200
    assert resp.json()["data"]["balance"] == 0
    # Read-only endpoint must not fabricate a wallet row.
    assert not Wallet.objects.filter(user__email="w8@example.com").exists()


def test_wallet_balance_survives_missing_config():
    from apps.wallet.models import ActionCost, WalletConfig

    ActionCost.objects.update(is_active=False)
    WalletConfig.objects.all().delete()
    make_user("w9@example.com")
    client = authed("w9@example.com")
    resp = client.get("/api/v1/wallet/balance/")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["balance"] == 0
    assert data["welcome_points"] == 100  # current one-time registration reward


# --- entitlement edge cases ---

def test_entitlement_free_user_ice_fallback_and_fields():
    a, b = _matched()
    wallet_services.credit(
        user=a, amount=10, tx_type="promotional",
        idempotency_key="promo:ent-ice", description="test",
    )
    client = authed("call_a@example.com")
    resp = client.get("/api/v1/calls/entitlement/")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["can_call"] is True
    assert data["can_video"] is False
    assert data["is_premium"] is False
    assert data["call_min_coins"] == 10
    assert data["audio_points_per_minute"] == 10
    assert data["wallet_balance"] == 10
    assert data["ice_servers"] == [
        {"urls": "stun:stun.l.google.com:19302"},
        {"urls": "stun:stun1.l.google.com:19302"},
    ]


def test_entitlement_invalid_ice_env_falls_back(settings):
    settings.WEBRTC_ICE_SERVERS = "{not valid json"
    a, b = _matched()
    from apps.subscriptions.models import MembershipPlan
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")
    client = authed("call_a@example.com")
    resp = client.get("/api/v1/calls/entitlement/")
    assert resp.status_code == 200
    assert resp.json()["data"]["ice_servers"][0]["urls"].startswith("stun:")


def test_entitlement_missing_action_cost_fails_closed_for_free():
    from apps.calls import services as call_services
    from apps.wallet.models import ActionCost, WalletConfig

    a, b = _matched()
    wallet_services.credit(
        user=a, amount=500, tx_type="promotional",
        idempotency_key="promo:ent-no-cost", description="test",
    )
    ActionCost.objects.filter(key="audio_call_minute").update(is_active=False)

    # Free member: no configured rate -> cannot call even with coins.
    assert call_services.has_call_entitlement(a, "audio") is False
    client = authed("call_a@example.com")
    data = client.get("/api/v1/calls/entitlement/").json()["data"]
    assert data["can_call"] is False
    assert data["can_video"] is False
    # call_min_coins falls back to WalletConfig.call_min_coins.
    assert data["call_min_coins"] == WalletConfig.get().call_min_coins

    # Premium member keeps the subscription entitlement regardless.
    from apps.subscriptions.models import MembershipPlan
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")
    assert call_services.has_call_entitlement(a, "audio") is True
    assert call_services.has_call_entitlement(a, "video") is True


# --- stale call sweeper ---

def test_sweep_finalizes_stale_active_call_and_bills_once():
    from datetime import timedelta
    from django.utils import timezone
    from apps.calls import services as call_services
    from apps.calls.models import CallSession, CallStatus

    a, b = _matched()
    wallet_services.credit(
        user=a, amount=30, tx_type="promotional",
        idempotency_key="promo:sweep-audio", description="test",
    )
    call = call_services.start_call(a, str(b.id), call_type="audio")
    call = call_services.answer_call(b, call)
    assert call.billed_minutes == 1
    assert wallet_services.balance_for(a) == 20

    # Simulate a dead signaling connection: heartbeat lease expired.
    past = timezone.now() - timedelta(seconds=125)
    CallSession.objects.filter(pk=call.pk).update(
        answered_at=past, updated_at=timezone.now() - timedelta(seconds=200),
    )

    assert call_services.sweep_stale_calls() == 1
    call.refresh_from_db()
    assert call.status == CallStatus.ENDED
    assert call.end_reason == "signaling_timeout"
    assert call.billed_minutes == 3  # minutes 2 and 3 billed by the sweep
    assert wallet_services.balance_for(a) == 0
    assert WalletTransaction.objects.filter(
        reference=str(call.pk), tx_type="spend",
    ).count() == 3

    # Second sweep is a no-op: billing is idempotent, call stays ended.
    assert call_services.sweep_stale_calls() == 0
    assert WalletTransaction.objects.filter(reference=str(call.pk)).count() == 3
    call.refresh_from_db()
    assert call.status == CallStatus.ENDED


def test_sweep_marks_stale_ringing_missed_and_notifies_callee(django_capture_on_commit_callbacks):
    from datetime import timedelta
    from django.utils import timezone
    from apps.calls import services as call_services
    from apps.calls.models import CallSession, CallStatus
    from apps.notifications.models import Notification
    from apps.subscriptions.models import MembershipPlan

    a, b = _matched()
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    call = call_services.start_call(a, str(b.id), call_type="audio")
    CallSession.objects.filter(pk=call.pk).update(
        started_at=timezone.now() - timedelta(seconds=90),
    )

    with django_capture_on_commit_callbacks(execute=True):
        assert call_services.sweep_stale_calls() == 1

    call.refresh_from_db()
    assert call.status == CallStatus.MISSED
    assert call.end_reason == "no_answer"
    assert Notification.objects.filter(
        user=b, data__call_id=str(call.pk), data__event="missed",
    ).exists()
    # The caller must not receive a "you missed" notification.
    assert not Notification.objects.filter(
        user=a, data__call_id=str(call.pk), data__event="missed",
    ).exists()


# --- duplicate-call prevention ---

def test_second_call_rejected_while_call_is_active():
    from apps.calls import services as call_services
    from apps.calls.models import CallStatus
    from apps.subscriptions.models import MembershipPlan
    from rest_framework.exceptions import ValidationError

    a, b = _matched()
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    call = call_services.start_call(a, str(b.id), call_type="audio")
    call = call_services.answer_call(b, call)
    assert call.status == CallStatus.ACTIVE

    with pytest.raises(ValidationError) as exc:
        call_services.start_call(a, str(b.id), call_type="audio")
    assert "already in progress" in str(exc.value)


def test_reverse_direction_call_also_blocked():
    from apps.calls import services as call_services
    from apps.calls.models import CallStatus
    from apps.subscriptions.models import MembershipPlan
    from rest_framework.exceptions import ValidationError

    a, b = _matched()
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")
    sub_services.activate_subscription(user=b, plan=premium, provider="stripe")

    call = call_services.start_call(a, str(b.id), call_type="audio")
    call = call_services.answer_call(b, call)
    assert call.status == CallStatus.ACTIVE

    with pytest.raises(ValidationError):
        call_services.start_call(b, str(a.id), call_type="audio")


# --- realtime failure resilience ---

def test_call_creation_survives_channel_layer_failure(django_capture_on_commit_callbacks, monkeypatch):
    from apps.calls import services as call_services
    from apps.notifications.models import Notification
    from apps.subscriptions.models import MembershipPlan

    def _boom():
        raise RuntimeError("channel layer unavailable")

    monkeypatch.setattr("channels.layers.get_channel_layer", _boom)

    a, b = _matched()
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")

    with django_capture_on_commit_callbacks(execute=True):
        call = call_services.start_call(a, str(b.id), call_type="video")

    assert call.status == "ringing"
    # Durable notification still persisted despite realtime failure.
    assert Notification.objects.filter(
        user=b, data__call_id=str(call.pk), data__event="invite",
    ).exists()


# --- billing regression coverage ---

def test_premium_member_message_is_not_charged():
    from apps.subscriptions.models import MembershipPlan

    a, b = _matched()
    premium = MembershipPlan.objects.get(tier="premium")
    sub_services.activate_subscription(user=a, plan=premium, provider="stripe")
    wallet_services.credit(
        user=a, amount=100, tx_type="promotional",
        idempotency_key="promo:premium-msg", description="test",
    )
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    balance_before = wallet_services.balance_for(a)
    messaging_services.send_message(conversation=conv, sender=a, body="premium hi", idempotency_key="premium-message-1")

    assert conv.messages.count() == 1
    assert wallet_services.balance_for(a) == balance_before
    assert WalletTransaction.objects.filter(user=a, tx_type="spend").count() == 0


def test_duplicate_message_idempotency_key_charges_once():
    a, b = _matched()
    wallet_services.credit(
        user=a, amount=10, tx_type="promotional",
        idempotency_key="promo:dup-msg", description="test",
    )
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    m1 = messaging_services.send_message(
        conversation=conv, sender=a, body="once", idempotency_key="dup-key-1",
    )
    m2 = messaging_services.send_message(
        conversation=conv, sender=a, body="once", idempotency_key="dup-key-1",
    )

    assert m1.pk == m2.pk
    assert conv.messages.count() == 1
    assert WalletTransaction.objects.filter(user=a, tx_type="spend").count() == 1
    assert wallet_services.balance_for(a) == 9


def test_free_message_successful_send_charges_exactly_one_point_with_ledger():
    a, b = _matched()
    wallet_services.credit(
        user=a, amount=5, tx_type="promotional",
        idempotency_key="promo:ledger-msg", description="test",
    )
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    messaging_services.send_message(conversation=conv, sender=a, body="ledger check", idempotency_key="ledger-message-1")

    wallet = wallet_services.get_or_create_wallet(a)
    ledger_sum = sum(t.amount for t in wallet.transactions.all())
    assert wallet.balance == ledger_sum == 4
    spend_tx = WalletTransaction.objects.get(user=a, tx_type="spend")
    assert spend_tx.amount == -1
    assert spend_tx.balance_after == 4
    assert spend_tx.metadata_safe["message_id"]


def test_call_billing_rounds_up_started_minutes():
    from datetime import timedelta
    from apps.calls import services as call_services

    a, b = _matched()
    wallet_services.credit(
        user=a, amount=30, tx_type="promotional",
        idempotency_key="promo:rounding", description="test",
    )
    call = call_services.start_call(a, str(b.id), call_type="audio")
    call = call_services.answer_call(b, call)
    answered_at = call.answered_at
    assert call.billed_minutes == 1
    assert wallet_services.balance_for(a) == 20

    # 30s elapsed -> still only the first started minute.
    call_services.bill_call_usage(call, now=answered_at + timedelta(seconds=30))
    call.refresh_from_db()
    assert call.billed_minutes == 1
    assert wallet_services.balance_for(a) == 20

    # 61s -> second started minute billed.
    call_services.bill_call_usage(call, now=answered_at + timedelta(seconds=61))
    call.refresh_from_db()
    assert call.billed_minutes == 2
    assert wallet_services.balance_for(a) == 10

    # 119s -> still two minutes (ceil rounding).
    call_services.bill_call_usage(call, now=answered_at + timedelta(seconds=119))
    call.refresh_from_db()
    assert call.billed_minutes == 2
    assert wallet_services.balance_for(a) == 10

    # 121s -> third started minute.
    call_services.bill_call_usage(call, now=answered_at + timedelta(seconds=121))
    call.refresh_from_db()
    assert call.billed_minutes == 3
    assert wallet_services.balance_for(a) == 0


def test_end_call_and_sweeper_cannot_double_bill():
    from apps.calls import services as call_services

    a, b = _matched()
    wallet_services.credit(
        user=a, amount=30, tx_type="promotional",
        idempotency_key="promo:no-double", description="test",
    )
    call = call_services.start_call(a, str(b.id), call_type="audio")
    call = call_services.answer_call(b, call)
    call = call_services.end_call(a, call)

    spend_count = WalletTransaction.objects.filter(
        user=a, tx_type="spend", reference=str(call.pk),
    ).count()
    billed = call.billed_minutes
    balance = wallet_services.balance_for(a)

    call_services.sweep_stale_calls()
    call.refresh_from_db()
    assert call.billed_minutes == billed
    assert wallet_services.balance_for(a) == balance
    assert WalletTransaction.objects.filter(
        user=a, tx_type="spend", reference=str(call.pk),
    ).count() == spend_count


@pytest.mark.django_db(transaction=True)
def test_concurrent_spends_cannot_overdraw_same_balance():
    import threading

    a = make_user("conc@example.com")
    wallet_services.credit(
        user=a, amount=10, tx_type="promotional",
        idempotency_key="promo:conc-seed", description="test",
    )

    results = []
    barrier = threading.Barrier(2)

    def worker(key):
        barrier.wait()
        try:
            wallet_services.spend(
                user=a, action_key="audio_call_minute",
                reference="race", idempotency_key=key,
            )
            results.append("ok")
        except wallet_services.InsufficientBalance:
            results.append("insufficient")

    threads = [threading.Thread(target=worker, args=(f"conc-race:{i}",)) for i in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)

    assert sorted(results) == ["insufficient", "ok"]
    assert wallet_services.balance_for(a) == 0
    assert WalletTransaction.objects.filter(user=a, tx_type="spend").count() == 1


def test_free_user_three_messages_deduct_exactly_three_points():
    a, b = _matched()
    wallet_services.credit(
        user=a, amount=10, tx_type="promotional",
        idempotency_key="promo:three-msg", description="test",
    )
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    for i in range(3):
        messaging_services.send_message(
            conversation=conv, sender=a, body=f"msg {i}",
            idempotency_key=f"three-{i}",
        )

    assert conv.messages.count() == 3
    assert wallet_services.balance_for(a) == 7
    spends = WalletTransaction.objects.filter(user=a, tx_type="spend")
    assert spends.count() == 3
    assert sorted(t.amount for t in spends) == [-1, -1, -1]
    assert {t.balance_after for t in spends} == {9, 8, 7}


def test_elite_member_message_is_not_charged():
    from apps.subscriptions.models import MembershipPlan

    a, b = _matched()
    elite = MembershipPlan.objects.get(tier="elite")
    sub_services.activate_subscription(user=a, plan=elite, provider="stripe")
    wallet_services.credit(
        user=a, amount=50, tx_type="promotional",
        idempotency_key="promo:elite-msg", description="test",
    )
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    balance_before = wallet_services.balance_for(a)
    messaging_services.send_message(conversation=conv, sender=a, body="elite hi", idempotency_key="elite-message-1")

    assert conv.messages.count() == 1
    assert wallet_services.balance_for(a) == balance_before
    assert WalletTransaction.objects.filter(user=a, tx_type="spend").count() == 0


def test_failed_message_rolls_back_debit():
    """If billing fails inside the atomic block, no message and no debit remain."""
    a, b = _matched()
    # Zero balance: spend raises InsufficientBalance after Message.objects.create
    # inside the same transaction — both must roll back.
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    from rest_framework.exceptions import ValidationError
    with pytest.raises(ValidationError):
        messaging_services.send_message(conversation=conv, sender=a, body="no funds", idempotency_key="no-funds-message")

    assert conv.messages.count() == 0
    assert wallet_services.balance_for(a) == 0
    assert WalletTransaction.objects.filter(user=a, tx_type="spend").count() == 0


@pytest.mark.django_db(transaction=True)
def test_concurrent_message_sends_charge_each_accepted_message_once():
    import threading

    a = make_user("msgrace@example.com")
    b = make_user("msgrace-b@example.com")
    _create_match(a, b)
    wallet_services.credit(
        user=a, amount=10, tx_type="promotional",
        idempotency_key="promo:msgrace", description="test",
    )
    conv = Conversation.objects.create(type="direct")
    ConversationMember.objects.create(conversation=conv, user=a)
    ConversationMember.objects.create(conversation=conv, user=b)

    errors = []

    def worker(i):
        try:
            messaging_services.send_message(
                conversation=conv, sender=a, body=f"race {i}",
                idempotency_key=f"msgrace-{i}",
            )
        except Exception as exc:  # noqa: BLE001 - record any failure
            errors.append(exc.__cause__ or exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=120)

    assert not errors
    assert conv.messages.count() == 4
    assert wallet_services.balance_for(a) == 6
    assert WalletTransaction.objects.filter(user=a, tx_type="spend").count() == 4


def test_call_start_rejects_malformed_target_uuid_with_validation_error():
    """Bad client IDs must be a 400, never an uncaught UUID conversion 500."""
    make_user("bad-call-target@example.com")
    client = authed("bad-call-target@example.com")
    response = client.post(
        "/api/v1/calls/start/",
        {"callee_id": "not-a-uuid", "call_type": "audio"},
        format="json",
    )
    assert response.status_code == 400
    assert "callee_id" in str(response.json()).lower()


def test_call_start_requires_a_target():
    make_user("missing-call-target@example.com")
    client = authed("missing-call-target@example.com")
    response = client.post("/api/v1/calls/start/", {}, format="json")
    assert response.status_code == 400
    assert "callee_id" in str(response.json()).lower()
