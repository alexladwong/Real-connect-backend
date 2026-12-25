# Admin Operations Guide

## Daily operations

- **Dashboard** (`/admin-portal`): pick 7/30/90-day ranges. Metrics are live
  aggregates — users, active users (distinct successful logins), verified
  users, pending verifications, suspended accounts, active subscriptions,
  MRR (normalized per billing cycle), succeeded payments, open reports,
  open support cases, pending appeals. Trend sparklines cover registrations,
  matches, messages, payments and subscriptions.
- **Verifications**: review queue with status filter. Approve freely;
  rejection requires a reason (shown to the member). Decisions are recorded
  in `VerificationEvent` (append-only) and `AuditLog`.
- **Trust & Safety**: three tabs — report queue (resolve/dismiss/in-review
  with note), pending appeals (accept reinstates the account automatically),
  and moderation action history.
- **Subscriptions**: read-only plans (with entitlements) and subscription
  states. Lifecycle is provider-driven; there is intentionally no manual
  status edit.
- **Payments**: filter by status; issue refunds only on `succeeded`
  payments. Amount defaults to full; partial refunds supported. Every refund
  creates a `Refund` row processed by the provider and is audited.
- **Support**: filter by status and assignee (me/unassigned). Update status,
  resolution, assignee and append internal notes — notes are staff-only and
  never serialized to the member.
- **Staff**: grant/revoke roles and toggle staff access. Reason field feeds
  the audit log. Non-super-admins cannot touch admin/super_admin roles.
- **Audit**: filter by action, target type and target ID. Read-only.
- **System**: live health for database, Redis, Celery workers, email, Stripe,
  identity verification, geocoding, storage and django-axes. Statuses:
  operational / configured / degraded / unavailable.
- **Analytics**: daily series (registrations, active users, matches,
  messages, revenue) and aggregated breakdowns (country-level geography,
  account/subscription/verification status, report categories, login
  outcomes). No individual-level data.

## Sensitive-action rules

- User status changes require a reason → `AuditLog` (`admin.user_status`).
- Role changes require admin+; privileged roles require super_admin.
- Refunds are provider-verified; never mark payments successful manually.
- Verification rejection requires a documented reason.
- Private message content is never exposed in the portal; reports reference
  message IDs only.

## Emergency maintenance

Use `/admin/` (Django admin) for direct model inspection. AuditLog,
payments, login events and verification events are read-only there by
design.
