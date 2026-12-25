# Security Audit — Real-Connect Backend

Date: 2026-12-18. Scope: authentication, authorization, injection, transport,
data exposure, uploads, payments, admin boundaries. Method: code inspection +
test-suite verification + targeted runtime checks.

## Summary

No critical or high-severity *unresolved* security defects remain after the
fixes applied during this audit (see PRODUCTION_ACCEPTANCE_AUDIT.md). The
security model is consistently enforced: server-side session auth, object-level
scoping, role-gated staff APIs, hashed single-use tokens, signed webhooks,
consent-gated precise location, and coarse-only public location data.

## Test evidence

| Area | Evidence |
|---|---|
| IDOR / object authz | `tests/test_messaging.py` (non-member 404s), `test_admin_api.py` (role boundaries), match detail returns 404 for non-participants |
| Privilege escalation | All user-facing serializers are read-only or whitelisted; `is_staff_user`/`status` not settable via API; `HasRole` checks `StaffRoleAssignment` server-side |
| Auth bypass | Suspended/deactivated users rejected by `can_authenticate` + `IsActiveAccount`; throttles on auth/location scopes; axes integration present |
| Rate limits | DRF scoped throttles (auth 10/min, location 30/min, user 300/min, anon 60/min); WS per-connection 30 msg/min |
| CSRF/CORS | Session auth + `SessionAuthentication` enforces CSRF on unsafe methods; `CORS_ALLOWED_ORIGINS` now a real list (was a substring-matchable string — fixed); credentials allowed only for listed origins |
| File uploads | Profile photos: type/size validation + EXIF strip + PIL verification; message attachments: MIME allowlist + 10 MB cap. **Gap:** see below |
| Webhooks | Stripe `construct_event` signature verification; verification provider HMAC-SHA256 (`hmac.compare_digest`); both reject unsigned/invalid payloads (verification webhook only bypasses when `DEBUG=True` and secret unset — dev only) |
| Sensitive data | Public profile serializer exposes city/country only — no coords, DOB, email, phone; location detection events store ~1 km-rounded coords + hashed IP; `ip_hash`/`last_login_ip_hash` are SHA-256, never raw IPs; payment `metadata_safe` naming discourages PAN storage |
| Payment state | No endpoint accepts client-supplied payment/subscription status; all transitions derive from signed webhooks or provider API calls |

## Findings

### Fixed during audit

- **CORS origin substring matching** (Medium → fixed): `CORS_ALLOWED_ORIGINS`
  was a string; cors-headers substring checks could admit unintended origins.
  Now `env.list`.
- **Unpaid subscription activation** (High → fixed): `checkout.session.completed`
  no longer grants entitlements when `payment_status` is `unpaid`.
- **Cancellation not propagated** (High → fixed): subscription cancel now calls
  Stripe `Subscription.modify(cancel_at_period_end=True)`.

### Open

- **MEDIUM — Unauthenticated media delivery.** `ProfilePhoto.image` and
  `MessageAttachment.file` URLs are direct filesystem/S3 URLs embedded in API
  responses. Anyone holding a URL can fetch the object; `content_type` is
  client-declared and filename extension preserved → stored-XSS/content-sniffing
  risk depending on web-server `Content-Type` handling. Photo URLs are only
  emitted for `APPROVED` photos and only to authenticated profile viewers, but
  URLs are bearer tokens once leaked (logs, referrers, forwards).
  *Recommendation:* serve media through an authenticated view or short-lived
  signed URLs; store attachments with sanitized extensions and serve with
  `Content-Disposition: attachment` + `X-Content-Type-Options: nosniff`.
  Until then, `/media/` must not be publicly exposed.
- **LOW — WS membership checked at connect only.** A removed member retains
  send capability until disconnect. In-memory rate limiter is per-process.
- **LOW — Verification webhook dev bypass.** With `IDENTITY_WEBHOOK_SECRET`
  unset and `DEBUG=True`, webhook payloads are accepted unverified. Production
  settings force `DEBUG=False`, so this cannot occur in production — keep it
  that way and ensure the secret is set.
- **LOW — axes backend warning.** `AUTHENTICATION_BACKENDS` should use
  `AxesStandaloneBackend`; currently a warning only.
- **INFO — Password policy.** Django password validators are used
  (`validate_password` in serializers); Argon2 is the hasher. Confirm
  `AUTH_PASSWORD_VALIDATORS` includes the common validators in base settings.

## Secrets & configuration

- `.env.example` documents all required vars; no secrets committed.
- Production requires: `SECRET_KEY`, `DATABASE_URL`, `REDIS_URL`,
  `CORS_ALLOWED_ORIGINS`, `STRIPE_SECRET_KEY`/`STRIPE_WEBHOOK_SECRET`,
  `IDENTITY_WEBHOOK_SECRET`, `IDENTITY_VERIFICATION_PROVIDER` keys,
  geocoding/IP-geo keys, email credentials, `TRUSTED_PROXY_COUNT` (set to the
  real proxy count in deployed environments or XFF spoofing becomes possible).
