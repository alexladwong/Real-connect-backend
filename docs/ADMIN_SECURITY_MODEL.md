# Admin Security Model

## Authentication

- Portal users authenticate through the standard Django session flow
  (`/api/v1/auth/login/`, Google sign-in, MFA verify).
- `REQUIRE_MFA_FOR_STAFF=true` (default): any account with `is_staff_user`
  or an active `StaffRoleAssignment` must complete TOTP MFA. Staff without
  an enrolled device get `mfa_setup_required` + a short-lived signed
  `mfa_token`; they enrol via `POST /auth/mfa/staff-setup/` (returns a TOTP
  secret/URI) and `POST /auth/mfa/staff-enable/` (verifies a code, activates
  the device, establishes the session). No session exists before MFA
  completes.
- MFA pending tokens expire after 5 minutes (`MFA_PENDING_TTL_SECONDS`).

## Authorization

- `HasRole` permission class checks active `StaffRoleAssignment` rows on
  every request — frontend visibility is never authorization.
- `IsStaffUser`/`is_staff_user` gates the admin API namespace.
- Object-level rules: users can only appeal moderation actions against
  themselves; support-case internal notes are staff-only
  (`SupportCaseSerializer` vs `SupportCasePublicSerializer`); assignees must
  be staff.

## Privilege-escalation guards

- Only `super_admin` may grant/revoke `admin` or `super_admin`.
- No self role modification or self staff-access removal.
- Role grants auto-enable `is_staff_user`; revoking the last role does not
  silently strip access (use the access endpoint, super_admin only).
- Django admin sensitive fields are read-only/excluded (passwords, TOTP
  secrets, public keys, payment state).

## Audit & integrity

- Every admin mutation writes `AuditLog` with actor, actor role, action,
  target, details and request ID.
- `AuditLog`, `LoginEvent`, `PaymentEvent`, `VerificationEvent`,
  `ModerationAction`, messages and reports are read-only in Django admin and
  have no update/delete API.
- Login events record outcome, IP hash, user agent, country and a
  `suspicious` flag; failed MFA attempts are flagged suspicious.
- Rate limiting: auth endpoints use the `auth` throttle scope.

## Data exposure rules

- Analytics uses aggregated counts only; geography is country-code level.
- Location coordinates are never returned by admin endpoints.
- Verification endpoints expose provider references/outcomes only — no
  documents or biometrics (never stored).
- Payment endpoints expose amounts/status/provider IDs — no card data or
  secrets.
- `internal_notes` on support cases never appear in user-facing payloads.

## Infrastructure

- `CSRF_TRUSTED_ORIGINS` now defaults to `CORS_ALLOWED_ORIGINS` — cookie-auth
  POSTs from the web origin pass Django's origin check.
- Production settings: secure cookies, `DEBUG=False`, whitelist hosts.
- django-axes tracks access failures (visible in `/admin/`).
