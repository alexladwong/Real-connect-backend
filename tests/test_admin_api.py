"""Admin API tests: user management, audit trail, support cases."""
import pytest
from rest_framework.test import APIClient

from apps.accounts.models import AccountStatus, User
from apps.audit.models import AuditLog, StaffRole, StaffRoleAssignment, SupportCase, SupportCaseStatus

pytestmark = pytest.mark.django_db

PASSWORD = "Str0ng!Passw0rd"


def make_user(email, roles=None, status=AccountStatus.ACTIVE):
    user = User.objects.create_user(
        email=email, password=PASSWORD, status=status,
        date_of_birth="1995-01-01", is_staff_user=bool(roles),
    )
    for role in roles or []:
        StaffRoleAssignment.objects.create(user=user, role=role)
    return user


def authed(email):
    client = APIClient()
    resp = client.post("/api/v1/auth/login/", {"email": email, "password": PASSWORD}, format="json")
    assert resp.status_code == 200, resp.content
    return client


def test_admin_user_list_requires_role():
    make_user("plain@example.com")
    client = authed("plain@example.com")
    resp = client.get("/api/v1/admin-api/users/")
    assert resp.status_code == 403


def test_admin_user_list_and_detail():
    make_user("target@example.com")
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = authed("admin@example.com")
    resp = client.get("/api/v1/admin-api/users/", {"email": "target@"})
    users = resp.json()["data"]["users"]
    assert len(users) == 1
    assert users[0]["email"] == "target@example.com"
    assert users[0]["roles"] == []

    user_id = users[0]["id"]
    resp = client.get(f"/api/v1/admin-api/users/{user_id}/")
    assert resp.json()["data"]["user"]["email"] == "target@example.com"


def test_admin_user_status_change_audited():
    target = make_user("sus@example.com")
    make_user("admin@example.com", roles=[StaffRole.ADMIN])
    client = authed("admin@example.com")
    resp = client.post(f"/api/v1/admin-api/users/{target.id}/status/", {
        "status": "suspended", "reason": "policy violation",
    }, format="json")
    assert resp.status_code == 200
    target.refresh_from_db()
    assert target.status == AccountStatus.SUSPENDED
    assert AuditLog.objects.filter(
        action="admin.user_status", target_id=str(target.id),
    ).exists()


def test_moderator_cannot_change_status():
    target = make_user("t2@example.com")
    make_user("mod@example.com", roles=[StaffRole.MODERATOR])
    client = authed("mod@example.com")
    resp = client.post(f"/api/v1/admin-api/users/{target.id}/status/", {
        "status": "suspended", "reason": "x",
    }, format="json")
    assert resp.status_code == 403


def test_audit_log_viewer():
    make_user("aud@example.com", roles=[StaffRole.ADMIN])
    AuditLog.objects.create(actor=User.objects.get(email="aud@example.com"),
                            action="test.action", target_type="user",
                            target_id="abc")
    client = authed("aud@example.com")
    resp = client.get("/api/v1/admin-api/audit/", {"action": "test.action"})
    entries = resp.json()["data"]["entries"]
    assert len(entries) == 1
    assert entries[0]["action"] == "test.action"


def test_support_case_lifecycle():
    make_user("cust@example.com")
    make_user("agent@example.com", roles=[StaffRole.SUPPORT_AGENT])
    client = authed("cust@example.com")
    resp = client.post("/api/v1/admin-api/support-cases/", {
        "subject": "Help", "body": "Cannot login",
    }, format="json")
    assert resp.status_code == 201
    case_id = resp.json()["data"]["case"]["id"]

    resp = client.get("/api/v1/admin-api/support-cases/list/")
    assert len(resp.json()["data"]["cases"]) == 1

    staff = authed("agent@example.com")
    resp = staff.get("/api/v1/admin-api/support-cases/admin/")
    assert len(resp.json()["data"]["cases"]) == 1

    resp = staff.post(f"/api/v1/admin-api/support-cases/admin/{case_id}/", {
        "status": "resolved", "resolution": "Fixed",
    }, format="json")
    assert resp.status_code == 200
    case = SupportCase.objects.get(id=case_id)
    assert case.status == SupportCaseStatus.RESOLVED
    assert case.resolved_at is not None
