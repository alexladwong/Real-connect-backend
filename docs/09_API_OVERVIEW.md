# API Overview

Base URL: `/api/v1/`. All responses use the `api_response` envelope
(`{"data": ..., "message": ...}` on success; consistent error shape with
request IDs). Auth is session-based (cookie) with CSRF; WebSocket auth uses
the session cookie. All timestamps are ISO-8601 UTC; public IDs are UUIDs.

Interactive docs: `/api/docs/` (Swagger UI), schema at `/api/schema/`.

## Domains

| Prefix | App | Highlights |
|---|---|---|
| `auth/` | accounts | register, login/logout, email verify, password reset/change, TOTP MFA, passkeys (WebAuthn), session list/revoke |
| `accounts/` | accounts | `/me` profile summary |
| `profiles/` | profiles | profile CRUD, photo upload (EXIF stripped, private storage), primary photo, preferences, public profile view |
| `interests/` | interests | interest taxonomy + profile interests |
| `location/` | location | consent-gated device location, reverse geocode, IP fallback, preferences, travel mode |
| `discovery/` | discovery | nearby/global feed with filters, PostGIS distance scoring |
| `likes/ passes/ matches/` | matchmaking | swipe actions, mutual-match creation, match feedback, unmatch |
| `conversations/ messages/` | messaging | REST threads + `ws/conversations/{id}/` realtime, receipts, reactions |
| `notifications/` | notifications | inbox, read state, preferences, push device registration |
| `verification/` | verification | identity verification requests, provider sync/webhook, staff queue/review |
| `safety/` | safety | block/unblock, report creation |
| `moderation/` | moderation | staff report queue, moderation actions, appeals |
| `subscriptions/` | subscriptions | plans, entitlements, Stripe checkout, cancel |
| `payments/` | payments | Stripe webhook (signed, idempotent), history, refunds (finance role) |
| `admin-api/` | audit | staff user lookup/status, audit log, support cases |
| `ai/` | ai | provider status, bio suggestions, AI Matchmaker assistant + conversation history, NL match discovery, compatibility explanations, AI preferences/memory controls, recommendation feedback, conversation coach (starters/suggest/coach/translate), relationship companion, date planning (suggestions, venues, invitations, confirm, feedback) |
| `admin-api/ai/` | audit | staff AI stats, provider health, feature config (admin roles; analytics_viewer read-only) |
| `health/` | common | liveness/readiness |

See `docs/06_AUTHENTICATION.md`, `docs/07_PAYMENTS_SUBSCRIPTIONS.md`,
`docs/08_ADMIN_API.md` for domain details.
