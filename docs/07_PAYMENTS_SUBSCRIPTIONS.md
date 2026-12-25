# Subscriptions & Payments

## Models

- `MembershipPlan` — free/premium/elite tiers seeded by data migration; JSON `entitlements` map.
- `Subscription` — per-user, links plan + provider subscription id, `cancel_at_period_end`, period end.
- `Entitlement` — cached per-user resolved entitlement values.
- `Payment` / `PaymentEvent` / `Refund` — provider-agnostic records; `PaymentEvent` enforces idempotent webhook processing via unique `event_id`.

## Endpoints

| Endpoint | Auth | Description |
|---|---|---|
| `GET /api/v1/subscriptions/plans/` | active | List plans + entitlements |
| `GET /api/v1/subscriptions/entitlements/` | active | Resolved entitlements for caller |
| `GET /api/v1/subscriptions/current/` | active | Active subscription |
| `POST /api/v1/subscriptions/checkout/` | active | Create Stripe Checkout session (requires `STRIPE_SECRET_KEY` + plan price id) |
| `POST /api/v1/subscriptions/cancel/` | active | Cancel at period end |
| `POST /api/v1/payments/webhook/` | Stripe signature | Idempotent event processor |
| `GET /api/v1/payments/history/` | active | Own payments |
| `POST /api/v1/payments/refunds/` | finance/admin | Request refund |

## Webhook idempotency

`PaymentEvent.event_id` is unique; `process_webhook_event` returns early for duplicates, so Stripe retries are safe. All events are recorded before processing.

## Provider gating

Without `STRIPE_SECRET_KEY`, checkout returns 400 and webhooks fail signature verification — adapters never fake success.
