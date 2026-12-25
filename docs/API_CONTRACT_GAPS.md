# API Contract Gaps

Status of OpenAPI documentation coverage after the schema-enrichment pass.

## Envelope convention

All API views return through `apps.common.pagination.api_response`:

- Success: `{"data": <payload>, "message": <optional string>}`
- Error: `{"error": {"code", "message", "details", "request_id"}}`

`apps/common/schema.py` provides `envelope()`, `ok()`, and `created()` helpers
that wrap a data serializer in that envelope for `@extend_schema`.

## Covered

Every view under `apps/` now declares `extend_schema` request/response types:

- accounts (register, login, google, logout, me, email verify/resend,
  password reset/change, MFA, sessions, passkeys)
- profiles (profile, public profile, photos, preferences)
- interests (DRF ViewSet — array response generated automatically)
- location (consent, resolve, current, refresh, manual, preferences,
  discovery anchor, travel mode)
- discovery feed, matchmaking (like/pass/matches/feedback)
- messaging (conversations, messages, read receipts, reactions)
- notifications (list/read/preferences/push devices)
- verification (user + staff queues, webhook)
- safety (blocks, reports), moderation (queues, actions, appeals)
- subscriptions (plans, current, entitlements, checkout, cancel)
- payments (history, admin list, refunds)
- admin API (users, audit log, support cases)

`manage.py spectacular` reports **0 errors**; a programmatic scan of the
generated schema found **0 empty response schemas**.

## Known remaining gaps

| Area | Detail |
| --- | --- |
| Error responses | Only success envelopes are typed per-endpoint. The shared error shape is uniform but not attached to each operation's `4xx/5xx` responses. |
| Webhooks | `POST /payments/webhook/` and `POST /verification/webhook/` accept provider-signed raw bodies; request bodies are intentionally untyped (signature-verified upstream). |
| `PATCH /auth/me/` | Frontend `updateMe` sends `phone`, but the view only persists `display_name`/`date_of_birth`. Align one side. |
| Interests list | Returns a bare JSON array (no envelope) — frontend already handles this; documented as array in schema. |
| Notifications list | Cursor-paginated `{next, previous, results}` — annotated, but `next`/`previous` are opaque cursor URLs. |
| Operation ID collisions | drf-spectacular emits ~50 warnings for duplicate `operationId`s on list/detail routes sharing a view (e.g. `notifications/devices/` GET vs `/{id}/` DELETE resolved via `HasRole`-style collisions); cosmetic only, resolved with numeral suffixes. |
| Composite `data` payloads | Some endpoints return `{"user": ...}`, `{"profile": ...}` etc. — typed via `inline_serializer`, but deeply nested provider payloads (e.g. passkey `options`, Stripe `checkout_url`) are `DictField`/`URLField` approximations. |

## Verification commands

```bash
DJANGO_SETTINGS_MODULE=config.settings.development \
  .venv/bin/python manage.py spectacular --file /tmp/schema.yml
# expect: Errors: 0
```
