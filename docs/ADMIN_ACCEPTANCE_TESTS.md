# Admin Acceptance Tests

Automated coverage lives in `backend/tests/test_admin_ops.py` (19 tests)
plus the pre-existing `test_admin_api.py`, `test_safety_moderation.py` and
`test_payments.py` role tests.

## Verified behaviours

| Area | Test(s) | Result |
|---|---|---|
| Dashboard authz | `test_dashboard_requires_role` | 403 for non-staff |
| Dashboard metrics/trends | `test_dashboard_metrics_and_trends` | real counts for users, verifications, subscriptions, payments, reports |
| Analytics viewer scope | `test_dashboard_analytics_viewer_role` | dashboard+analytics 200; staff/finance 403 |
| Analytics breakdowns | `test_analytics_breakdowns` | geography/status/series keys present |
| Finance role boundary | `test_admin_subscriptions_requires_finance_role`, `test_admin_plans_list` | moderator 403; finance/admin 200 |
| Staff list & role grant/revoke | `test_staff_list_and_role_grant` | grant sets `is_staff_user`, revoke audited |
| Privileged role guard | `test_non_super_admin_cannot_grant_admin_role`, `test_super_admin_can_grant_admin_role` | admin→super_admin grant 403; super_admin 200 |
| Self-modification guard | `test_cannot_modify_own_roles` | 403 |
| Staff access toggle | `test_staff_access_toggle_requires_super_admin` | admin 403, super_admin 200 |
| System health | `test_system_health` | DB operational; moderator 403 |
| Support assignment/notes | `test_support_case_assignment_and_notes` | assignment + internal note saved; notes absent from member payload; `assigned_to=me` filter |
| Enriched user detail | `test_admin_user_detail_enriched` | profile/verifications/cases/login_events present |
| User list filters/pagination | `test_admin_user_list_filters_and_pagination` | email filter + total/limit/offset |
| Staff MFA gate | `test_staff_without_mfa_gets_setup_required` | `mfa_setup_required`, no session |
| Staff MFA enrolment | `test_staff_mfa_setup_and_enable_flow`, `test_staff_mfa_rejects_bad_code` | TOTP enrol → session; bad code 401 |
| Non-staff unaffected | `test_regular_user_unaffected_by_staff_mfa` | normal login unchanged |

## Manual / live checks performed

- `pytest tests/` → **104 passed** (was 85; +19 new).
- `ruff check apps config integrations tests` → clean.
- `manage.py spectacular` → 0 errors.
- `manage.py makemigrations --check` → only `audit.0002_supportcase_internal_notes` (applied).
- `npx tsc --noEmit`, `npx eslint src`, `npx vitest run` (30), `npm run build` → clean.
- Django admin `/admin/` loads with all models registered; audit/payment/
  verification/login-event models are read-only.
- CSRF: `CSRF_TRUSTED_ORIGINS` defaults to `CORS_ALLOWED_ORIGINS`
  (`http://localhost:3000` in dev) — cookie-auth POSTs (e.g. logout) pass
  origin checks.

## Known limitations

- Celery health reports "degraded" when no worker is running (expected in
  dev; `CELERY_TASK_ALWAYS_EAGER=true` bypasses workers for email).
- Stripe/identity-verification/storage checks report `configured` based on
  credential presence, not a live provider handshake.
- Portal pages for non-admin roles render backend 403 states rather than
  hiding navigation per-role (deliberate: backend is the authority).
- The legacy `/admin/` web UI remains alongside `/admin-portal/`.
