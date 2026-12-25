# Security Plan

Aligned with OWASP ASVS / API Security Top 10.

## Authentication & sessions

- Custom user model, email login, Argon2id password hashing (PBKDF2 fallback).
- Email verification and single-use, expiring password reset tokens (hashed at rest).
- TOTP MFA (`pyotp`) with per-device secrets; staff MFA enforceable via
  `REQUIRE_MFA_FOR_STAFF`.
- Passkey (WebAuthn) credential storage via `webauthn`.
- Server-side `UserSession` records allow revocation; suspicious-login
  detection via `LoginEvent` (IP hashed, never stored raw).
- django-axes brute-force protection on auth endpoints.

## Authorization

- DRF permissions per view; object-level checks on every user-owned resource
  (no IDOR via UUID guessing).
- Staff roles (`StaffRole`) gate the admin API; Django superuser is not
  exposed through the admin API.

## Transport & browser

- HTTPS redirect, HSTS, secure cookies, CSP at the web layer (production).
- CORS allowlist via `CORS_ALLOWED_ORIGINS`; credentials enabled only for
  allowlisted origins.

## Data protection

- Precise GPS coordinates restricted to location services; public APIs expose
  only coarse location. IP addresses stored hashed or truncated with
  retention limits (`IP_RETENTION_DAYS`).
- Profile photos: private storage, type/size validation, EXIF/GPS stripping,
  short-lived signed URLs.
- Identity documents: provider references only; raw documents not stored.
- Consent recorded in `ConsentRecord` (purpose, policy version, granted,
  revoked_at) — client booleans are never trusted.

## Payments & webhooks

- Stripe Checkout; webhook signatures verified; `PaymentEvent` idempotency
  keys prevent replay; financial state changes in transactions.

## Abuse controls

- DRF throttles (anon/user/auth/location/messaging scopes).
- Registration/login rate limits, disposable-email checks optional.
- File upload allowlist (images only), malware-scan hook point.

## Monitoring

- Sentry SDK (env-gated), structlog JSON logging, request IDs, audit log for
  staff actions. Secrets only via environment variables.
