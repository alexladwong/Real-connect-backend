# Admin Dashboard API

All endpoints live under `/api/v1/admin-api/` and return the standard
`{data, message}` envelope. Errors use `{error: {code, message, details}}`.
Every endpoint requires an authenticated staff user with the listed role.

## `GET /admin-api/dashboard/`

Roles: `admin`, `super_admin`, `analytics_viewer`.

Query params: `days` (1–365, default 30) or `from`/`to` ISO dates.

```json
{
  "data": {
    "range": {"from": "2026-11-19", "to": "2026-12-18", "days": 30},
    "metrics": {
      "users_total": 0, "users_new": 0, "active_users": 0,
      "verified_users": 0, "pending_verifications": 0,
      "suspended_users": 0, "active_subscriptions": 0, "mrr_cents": 0,
      "payments_succeeded_count": 0, "payments_succeeded_cents": 0,
      "pending_reports": 0, "open_support_cases": 0, "pending_appeals": 0
    },
    "trends": {
      "registrations": [{"date": "...", "count": 0}],
      "matches": [], "messages": [], "payments": [], "subscriptions": []
    },
    "recent_moderation": [{"id": "", "action": "", "reason": "", "target_user_id": null, "actor_email": "", "created_at": ""}]
  }
}
```

Notes: `active_users` = distinct users with a successful `LoginEvent` in
range. `mrr_cents` normalizes each active/trialing subscription's plan price
by billing cycle (weekly ÷ 4.33-equivalent via `BILLING_CYCLE_MONTHS`).
`verified_users` = distinct users with an approved `VerificationRequest`.

## `GET /admin-api/analytics/`

Roles: same as dashboard.

Returns `range`, `series` (registrations, active_users, matches, messages,
payments_cents) and `breakdowns` (geography by `Profile.country_code`,
account_status, subscription_status, verification_status, report_categories,
login_outcomes). All aggregates — no PII.

## `GET /admin-api/users/`

Roles: `admin`, `super_admin`, `support_agent`.

Params: `email` (icontains), `user_id`, `status`, `verified=true|false`,
`staff=true`, `ordering` (`created_at|email|status|last_active`, `-` prefix
for desc), `limit` (≤200, default 50), `offset`.

Returns `{users, total, limit, offset}`.

## `GET /admin-api/users/{id}/`

Same roles. Returns `{user, profile, verifications, subscription,
reports_received, support_cases, moderation_actions, login_events}`.
Login events include `suspicious` flag; no credentials or tokens.

## `POST /admin-api/users/{id}/status/`

Roles: `admin`, `super_admin`. Body: `{status: active|suspended|deleted,
reason}`. Reason required; audited as `admin.user_status`.

## `GET /admin-api/subscriptions/` · `GET /admin-api/plans/`

Roles: `finance_officer`, `admin`, `super_admin`. Subscriptions accept
`status` and `email` filters; plans include entitlement keys.

## `GET /admin-api/staff/` · `POST /admin-api/staff/{id}/roles/` · `POST /admin-api/staff/{id}/access/`

Roles: `admin`, `super_admin` (access endpoint: `super_admin` only).
Roles body: `{role, action: grant|revoke, reason?}`. Access body:
`{is_staff_user, reason?}`.

## `GET /admin-api/system/health/`

Roles: `admin`, `super_admin`. Returns `{overall, checked_at, checks}` where
each check is `{status: operational|configured|degraded|unavailable,
detail}`. Checks: database, redis, celery, email, stripe,
identity_verification, geocoding, storage, axes.

## `GET /admin-api/audit/`

Roles: `admin`, `super_admin`. Params: `action`, `target_type`,
`target_id` (icontains). Returns latest 200 entries.

## Support cases

- `POST /admin-api/support-cases/` (member): `{subject, body}` → 201.
- `GET /admin-api/support-cases/list/` (member): own cases, public shape.
- `GET /admin-api/support-cases/admin/` (staff): params `status`,
  `assigned_to` (`me`, `unassigned`, or user UUID).
- `POST /admin-api/support-cases/admin/{id}/` (staff): `{status?,
  resolution?, assigned_to? (UUID|null), note?}` — `note` appends to
  `internal_notes` (staff-only).
