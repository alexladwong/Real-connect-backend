# Admin Portal Architecture

Two complementary administration surfaces exist:

## A. Django technical admin — `/admin/`

Standard Django admin for database-level inspection and emergency maintenance.
All project models are registered (`apps/*/admin.py`). Sensitive append-only
records (`AuditLog`, `LoginEvent`, `PaymentEvent`, `VerificationEvent`,
`Message`, `Swipe`, `Notification`, `Report`, `ModerationAction`, tokens and
credentials) are registered read-only or with restricted permissions.
`MFADevice.secret`, `PasskeyCredential.public_key`, `Payment` state and
`User.password` are never editable through the admin.

Celery Beat periodic tasks and django-axes logs remain manageable here.
`debug_toolbar` is development-only (gated on `INSTALLED_APPS`).

## B. Operations portal — `/admin-portal/`

Next.js app (`web/src/app/admin-portal/`) consuming the DRF admin API under
`/api/v1/admin-api/` plus the domain staff endpoints (`/moderation/`,
`/verification/staff/`, `/payments/admin/`). The legacy `/admin/` web pages
remain functional but the portal is the supported interface.

### Route map

| Route | Backend endpoints | Roles |
|---|---|---|
| `/admin-portal` | `GET admin-api/dashboard/` | admin, super_admin, analytics_viewer |
| `/admin-portal/users`, `/users/[id]` | `admin-api/users/*` | support_agent+, admin actions admin+ |
| `/admin-portal/verifications` | `verification/staff/*` | verification_officer, moderator, admin |
| `/admin-portal/safety` | `moderation/reports|appeals|actions` | moderator+, support_agent (read) |
| `/admin-portal/subscriptions` | `admin-api/subscriptions/`, `admin-api/plans/` | finance_officer, admin |
| `/admin-portal/payments` | `payments/admin/`, `payments/refunds/` | finance_officer, admin |
| `/admin-portal/support` | `admin-api/support-cases/admin/*` | support_agent+ |
| `/admin-portal/staff` | `admin-api/staff/*` | admin, super_admin |
| `/admin-portal/audit` | `admin-api/audit/` | admin, super_admin |
| `/admin-portal/system` | `admin-api/system/health/` | admin, super_admin |
| `/admin-portal/analytics` | `admin-api/analytics/` | admin, super_admin, analytics_viewer |

### Authorization model

- `User.is_staff_user` gates the admin API surface (`HasRole` also required).
- `StaffRoleAssignment` rows map users to roles — Django Groups are **not**
  used; the custom model is the single source of truth (see
  `ADMIN_ROLE_PERMISSION_MATRIX.md`).
- Every mutation writes an `AuditLog` row (`actor`, `actor_role`, `action`,
  `target`, `details`, `request_id`).
- The portal shell calls a staff-only endpoint to detect access; this is UX
  gating only — the backend authorizes every request independently.

### New backend modules

- `apps/audit/ops.py` — dashboard, analytics, subscriptions, plans, staff
  management, system health views.
- `apps/audit/views.py` — enriched `AdminUserDetailView` (profile,
  verifications, subscription, reports, support cases, moderation actions,
  login events); user list search/filters/sort/pagination; support-case
  assignment + internal notes.
- `apps/accounts` — `REQUIRE_MFA_FOR_STAFF` enforcement at password and
  Google login; pending-MFA bootstrap endpoints
  `POST /auth/mfa/staff-setup/` and `POST /auth/mfa/staff-enable/`.
