# Backend Architecture

Modular Django monolith. Django is the single source of truth for business
logic and data. Domains are separated into Django apps under `apps/`; each
app follows the layering: models → services → selectors → serializers →
views → permissions → tasks.

## Apps

| App | Responsibility |
|-----|----------------|
| common | Base models, pagination, error envelope, middleware, shared permissions |
| accounts | Users, sessions, email/password tokens, MFA, passkeys, login events, consent |
| profiles | User profiles, photos, preferences, completion |
| interests | Interest taxonomy and profile-interest links |
| location | Device/IP location, consent, geocoding, travel mode |
| discovery | Search/recommendation feed |
| matchmaking | Likes, passes, matches, feedback, scoring weights |
| messaging | Conversations, messages, attachments, receipts, WebSocket consumer |
| notifications | In-app/email/push notification pipeline |
| verification | Identity/document/liveness verification workflow |
| subscriptions | Membership plans and entitlements |
| payments | Checkout, webhooks, refunds, billing history |
| moderation | Reports queue, moderation actions, appeals |
| safety | Blocks and user-facing safety controls |
| analytics | Product analytics events |
| audit | Staff roles, audit log, support cases |

## Integrations

`integrations/` contains provider adapters: geocoding, IP geolocation,
identity verification, payments (Stripe), email, push notifications, storage.
Adapters are selected via environment variables and degrade gracefully when
credentials are absent — they never fabricate success.

## Async

- Celery + Redis for email, push, geocoding and webhook side effects.
- Django Channels + Redis channel layer for WebSocket messaging.
- ASGI entrypoint (`config.asgi`) serves HTTP and WS; WSGI retained for
  compatibility.

## API

REST under `/api/v1/`, OpenAPI via drf-spectacular at `/api/schema/` and
`/api/docs/`. Consistent error envelope, cursor pagination, UUID public IDs,
ISO-8601 UTC timestamps, `X-Request-ID` tracing.
