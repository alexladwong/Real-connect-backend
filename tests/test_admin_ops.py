"""Admin operations API tests: dashboard, analytics, subscriptions, staff
roles, system health, staff MFA enforcement, support-case assignment."""
import pyotp
import pytest
from django.utils import timezone
from rest_framework.test import APIClient, override_settings

from apps.accounts.models import AccountStatus, User
from apps.audit.models import AuditLog, StaffRole, StaffRoleAssignment, SupportCase
from apps.payments.models import Payment, PaymentStatus
from apps.safety.models import Report, ReportCategory
from apps.subscriptions.models import MembershipPlan, Subscription, SubscriptionStatus
from apps.verification.models import VerificationRequest, VerificationStatus, VerificationType

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_user(email, roles=None, status=AccountStatus.ACTIVE, staff=False):
    user = User.objects.create_user(
        email=email, password=PASSWORD, status=status,
        date_of_birth="1995-01-01", is_staff_user=staff or bool(roles),
    )
    for role in roles or []:
        StaffRoleAssignment.objects.create(user=user, role=role)
    return user


def authed(email):
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client


# ---------------------------------------------------------------------------
# Dashboard & analytics
# ---------------------------------------------------------------------------

def test_dashboard_requires_role():
    make_user("plain@example.com")
    client = authed("plain@example.com")
    assert client.get("/api/v1/admin-api/dashboard/").status_code == 403


def test_dashboard_metrics_and_trends():
    make_user("u1@example.com")
    make_user("u2@example.com")
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    target = User.objects.get(email="u1@example.com")
    VerificationRequest.objects.create(
        user=target, type=VerificationType.IDENTITY, status=VerificationStatus.PENDING,
    )
    plan = MembershipPlan.objects.get(tier="elite")
    sub = Subscription.objects.create(
        user=target, plan=plan, status=SubscriptionStatus.ACTIVE,
        current_period_start=timezone.now(), current_period_end=timezone.now() + timezone.timedelta(days=30),
    )
    Payment.objects.create(
        user=target, subscription=sub, amount_cents=2999, currency="USD",
        status=PaymentStatus.SUCCEEDED, paid_at=timezone.now(),
    )
    reporter = User.objects.get(email="u2@example.com")
    Report.objects.create(
        reporter=reporter, target_type="user", target_id=target.id,
        reported_user=target, category=ReportCategory.HARASSMENT,
    )
    client = authed("admin@example.com")
    resp = client.get("/api/v1/admin-api/dashboard/", {"days": "30"})
    assert resp.status_code == 200, resp.content
    data = resp.json()["data"]
    assert data["metrics"]["users_total"] >= 3
    assert data["metrics"]["users_new"] >= 3
    assert data["metrics"]["pending_verifications"] == 1
    assert data["metrics"]["pending_reports"] == 1
    assert data["metrics"]["active_subscriptions"] == 1
    assert data["metrics"]["payments_succeeded_cents"] == 2999
    assert "registrations" in data["trends"]
    assert data["range"]["days"] == 30


def test_dashboard_analytics_viewer_role():
    make_user("viewer@example.com", roles=[StaffRole.ANALYTICS_VIEWER])
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = authed("viewer@example.com")
    assert client.get("/api/v1/admin-api/dashboard/").status_code == 200
    assert client.get("/api/v1/admin-api/analytics/").status_code == 200
    # ...but not staff management or finance
    assert client.get("/api/v1/admin-api/staff/").status_code == 403
    assert client.get("/api/v1/admin-api/subscriptions/").status_code == 403


def test_analytics_breakdowns():
    make_user("u1@example.com", roles=[StaffRole.ADMIN])
    client = authed("u1@example.com")
    resp = client.get("/api/v1/admin-api/analytics/")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert "geography" in data["breakdowns"]
    assert "account_status" in data["breakdowns"]
    assert "series" in data


# ---------------------------------------------------------------------------
# Subscriptions admin
# ---------------------------------------------------------------------------

def test_admin_subscriptions_requires_finance_role():
    make_user("mod@example.com", roles=[StaffRole.MODERATOR])
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    assert authed("mod@example.com").get("/api/v1/admin-api/subscriptions/").status_code == 403
    resp = authed("admin@example.com").get("/api/v1/admin-api/subscriptions/")
    assert resp.status_code == 200
    assert "subscriptions" in resp.json()["data"]


def test_admin_plans_list():
    MembershipPlan.objects.get(tier="elite")
    make_user("fin@example.com", roles=[StaffRole.FINANCE_OFFICER])
    resp = authed("fin@example.com").get("/api/v1/admin-api/plans/")
    assert resp.status_code == 200
    plans = resp.json()["data"]["plans"]
    assert any(p["tier"] == "elite" for p in plans)


# ---------------------------------------------------------------------------
# Staff role management
# ---------------------------------------------------------------------------

def test_staff_list_and_role_grant():
    target = make_user("target@example.com")
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = authed("admin@example.com")
    resp = client.get("/api/v1/admin-api/staff/")
    assert resp.status_code == 200

    resp = client.post(
        f"/api/v1/admin-api/staff/{target.id}/roles/",
        {"role": StaffRole.MODERATOR, "action": "grant", "reason": "onboarding"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    roles = resp.json()["data"]["staff"]["roles"]
    assert any(r["role"] == "moderator" and r["is_active"] for r in roles)
    target.refresh_from_db()
    assert target.is_staff_user is True

    resp = client.post(
        f"/api/v1/admin-api/staff/{target.id}/roles/",
        {"role": StaffRole.MODERATOR, "action": "revoke"},
        format="json",
    )
    assert resp.status_code == 200
    assert AuditLog.objects.filter(action="admin.staff_role_revoke").exists()


def test_non_super_admin_cannot_grant_admin_role():
    target = make_user("target@example.com")
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = authed("admin@example.com")
    resp = client.post(
        f"/api/v1/admin-api/staff/{target.id}/roles/",
        {"role": StaffRole.SUPER_ADMIN, "action": "grant"},
        format="json",
    )
    assert resp.status_code == 403


def test_super_admin_can_grant_admin_role():
    target = make_user("target@example.com")
    make_user("root@example.com", roles=[StaffRole.SUPER_ADMIN])
    client = authed("root@example.com")
    resp = client.post(
        f"/api/v1/admin-api/staff/{target.id}/roles/",
        {"role": StaffRole.ADMIN, "action": "grant"},
        format="json",
    )
    assert resp.status_code == 200


def test_cannot_modify_own_roles():
    admin = make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = authed("admin@example.com")
    resp = client.post(
        f"/api/v1/admin-api/staff/{admin.id}/roles/",
        {"role": StaffRole.MODERATOR, "action": "grant"},
        format="json",
    )
    assert resp.status_code == 403


def test_staff_access_toggle_requires_super_admin():
    target = make_user("target@example.com")
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    make_user("root@example.com", roles=[StaffRole.SUPER_ADMIN])
    assert authed("admin@example.com").post(
        f"/api/v1/admin-api/staff/{target.id}/access/",
        {"is_staff_user": True}, format="json",
    ).status_code == 403
    resp = authed("root@example.com").post(
        f"/api/v1/admin-api/staff/{target.id}/access/",
        {"is_staff_user": True, "reason": "promote"}, format="json",
    )
    assert resp.status_code == 200
    target.refresh_from_db()
    assert target.is_staff_user is True


# ---------------------------------------------------------------------------
# System health
# ---------------------------------------------------------------------------

def test_system_health():
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    make_user("mod@example.com", roles=[StaffRole.MODERATOR])
    resp = authed("admin@example.com").get("/api/v1/admin-api/system/health/")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["overall"] in ("operational", "degraded")
    assert data["checks"]["database"]["status"] == "operational"
    assert "celery" in data["checks"]
    assert authed("mod@example.com").get("/api/v1/admin-api/system/health/").status_code == 403


# ---------------------------------------------------------------------------
# Support cases: assignment + internal notes privacy
# ---------------------------------------------------------------------------

def test_support_case_assignment_and_notes():
    make_user("member@example.com")
    agent = make_user("agent@example.com", roles=[StaffRole.SUPPORT_AGENT])
    make_user("admin@example.com", roles=[StaffRole.ADMIN])

    client = authed("member@example.com")
    resp = client.post(
        "/api/v1/admin-api/support-cases/",
        {"subject": "Help", "body": "Need help"}, format="json",
    )
    case_id = resp.json()["data"]["case"]["id"]

    staff = authed("agent@example.com")
    resp = staff.post(
        f"/api/v1/admin-api/support-cases/admin/{case_id}/",
        {"status": "in_progress", "assigned_to": str(agent.id), "note": "looking into it"},
        format="json",
    )
    assert resp.status_code == 200, resp.content
    case = resp.json()["data"]["case"]
    assert case["internal_notes"][0]["body"] == "looking into it"
    assert case["assigned_to_email"] == "agent@example.com"

    # Internal notes must never leak to the case owner.
    resp = client.get("/api/v1/admin-api/support-cases/list/")
    owner_case = resp.json()["data"]["cases"][0]
    assert "internal_notes" not in owner_case

    # Admin can filter by assignee.
    resp = authed("admin@example.com").get(
        "/api/v1/admin-api/support-cases/admin/", {"assigned_to": "me"}
    )
    assert resp.status_code == 200


# ---------------------------------------------------------------------------
# User detail enrichment
# ---------------------------------------------------------------------------

def test_admin_user_detail_enriched():
    target = make_user("target@example.com")
    VerificationRequest.objects.create(
        user=target, type=VerificationType.EMAIL, status=VerificationStatus.APPROVED,
    )
    SupportCase.objects.create(user=target, subject="q", body="b")
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = authed("admin@example.com")
    resp = client.get(f"/api/v1/admin-api/users/{target.id}/")
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["user"]["email"] == "target@example.com"
    assert len(data["verifications"]) == 1
    assert len(data["support_cases"]) == 1
    assert "login_events" in data


def test_admin_user_list_filters_and_pagination():
    make_user("a@example.com")
    make_user("b@example.com")
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = authed("admin@example.com")
    resp = client.get("/api/v1/admin-api/users/", {"email": "a@example", "limit": 10})
    data = resp.json()["data"]
    assert data["total"] >= 1
    assert all("a@example.com" in u["email"] for u in data["users"])


# ---------------------------------------------------------------------------
# Staff MFA enforcement
# ---------------------------------------------------------------------------

@override_settings(REQUIRE_MFA_FOR_STAFF=True)
def test_staff_without_mfa_gets_setup_required():
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"email": "admin@example.com", "password": PASSWORD}, format="json",
    )
    assert resp.status_code == 200
    data = resp.json()["data"]
    assert data["mfa_setup_required"] is True
    assert "mfa_token" in data
    # No session was established.
    assert client.get("/api/v1/admin-api/users/").status_code in (401, 403)


@override_settings(REQUIRE_MFA_FOR_STAFF=True)
def test_staff_mfa_setup_and_enable_flow():
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"email": "admin@example.com", "password": PASSWORD}, format="json",
    )
    mfa_token = resp.json()["data"]["mfa_token"]

    resp = client.post("/api/v1/auth/mfa/staff-setup/", {"mfa_token": mfa_token}, format="json")
    assert resp.status_code == 200, resp.content
    secret = resp.json()["data"]["secret"]
    assert "otpauth_uri" in resp.json()["data"]

    code = pyotp.TOTP(secret).now()
    resp = client.post(
        "/api/v1/auth/mfa/staff-enable/",
        {"mfa_token": mfa_token, "code": code}, format="json",
    )
    assert resp.status_code == 200, resp.content
    assert "user" in resp.json()["data"]
    # Session now works.
    assert client.get("/api/v1/admin-api/users/").status_code == 200


@override_settings(REQUIRE_MFA_FOR_STAFF=True)
def test_staff_mfa_rejects_bad_code():
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"email": "admin@example.com", "password": PASSWORD}, format="json",
    )
    mfa_token = resp.json()["data"]["mfa_token"]
    client.post("/api/v1/auth/mfa/staff-setup/", {"mfa_token": mfa_token}, format="json")
    resp = client.post(
        "/api/v1/auth/mfa/staff-enable/",
        {"mfa_token": mfa_token, "code": "000000"}, format="json",
    )
    assert resp.status_code == 401


@override_settings(REQUIRE_MFA_FOR_STAFF=True)
def test_regular_user_unaffected_by_staff_mfa():
    make_user("user@example.com")
    client = APIClient()
    resp = client.post(
        "/api/v1/auth/login/",
        {"email": "user@example.com", "password": PASSWORD}, format="json",
    )
    assert resp.status_code == 200
    assert "user" in resp.json()["data"]
