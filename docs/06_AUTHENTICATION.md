# Authentication

Session-based auth (Django sessions) with server-side `UserSession` records for
revocation. All endpoints under `/api/v1/auth/`.

## Endpoints

| Method | Path | Auth | Purpose |
|--------|------|------|---------|
| POST | /auth/register/ | anon | Create account (pending verification) |
| POST | /auth/login/ | anon | Email+password; returns `mfa_required`+`mfa_token` when MFA on |
| POST | /auth/logout/ | user | Revoke current session |
| GET/PATCH | /auth/me/ | user | Current user |
| POST | /auth/email/verify/ | anon | Consume verification token |
| POST | /auth/email/resend/ | user | Resend verification email |
| POST | /auth/password/reset/ | anon | Request reset (enumeration-safe) |
| POST | /auth/password/reset/confirm/ | anon | Consume reset token, set password |
| POST | /auth/password/change/ | user | Change password, revoke other sessions |
| POST | /auth/mfa/setup/ | user | Create TOTP secret + otpauth URI |
| POST | /auth/mfa/enable/ | user | Confirm TOTP code, enable MFA |
| POST | /auth/mfa/disable/ | user | Confirm TOTP code, disable MFA |
| POST | /auth/mfa/verify/ | anon | Complete MFA login challenge |
| POST | /auth/passkeys/register/options/ | user | WebAuthn registration options |
| POST | /auth/passkeys/register/verify/ | user | Verify attestation, store credential |
| GET/DELETE | /auth/passkeys/ (list) | user | Manage passkeys |
| POST | /auth/passkeys/authenticate/options/ | anon | Assertion options (+state) |
| POST | /auth/passkeys/authenticate/verify/ | anon | Verify assertion, establish session |
| GET | /accounts/sessions/ | user | List active sessions |
| DELETE | /accounts/sessions/{id}/ | user | Revoke one session |
| POST | /accounts/sessions/revoke-all/ | user | Revoke all but current |

## Notes

- Tokens (email verify, password reset) are stored hashed (SHA-256); raw tokens
  only exist in the emailed link.
- MFA pending tokens are Django-signed, 5-minute TTL.
- Passkey challenges are cached server-side (5-minute TTL); auth ceremonies
  are bound to a `state` value to prevent cross-user challenge reuse.
- Suspended/deactivated accounts get a distinct `account_unavailable` error;
  brute-force protection via django-axes plus `auth` throttle scope.
