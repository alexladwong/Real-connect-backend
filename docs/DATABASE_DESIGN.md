# Database Design

PostgreSQL 17 + PostGIS. UUID primary keys throughout (`common.TimeStampedModel`).

## Core entities (implemented in Phase 1)

- `accounts_user` — UUID pk, unique email, status enum
  (pending_verification/active/suspended/restricted/deactivated/
  deletion_pending/deleted), email/phone verification timestamps, MFA flag,
  `is_staff_user`, `is_adult_confirmed`, soft-delete via `deleted_at`.
- `accounts_usersession` — revocable session records keyed by session_key.
- `accounts_emailverification` / `accounts_passwordreset` — hashed single-use
  tokens with expiry and consumption timestamps.
- `accounts_mfadevice` — TOTP secrets per device.
- `accounts_passkeycredential` — WebAuthn credential id, public key, sign counter.
- `accounts_loginevent` — outcome, hashed IP, user agent, suspicious flag.
- `accounts_consentrecord` — purpose + policy_version + granted, partial unique
  constraint on active grants.

## Planned domains

- profiles: Profile, ProfilePhoto, ProfilePreference, ProfileLanguage
- interests: Interest, ProfileInterest
- location: UserLocation (PostGIS PointField), LocationPreference,
  LocationConsent, LocationDetectionEvent, TravelMode
- matchmaking: Like, Pass, Match, MatchFeedback, ScoringWeight,
  RecommendationEvent
- messaging: Conversation, ConversationMember, Message, MessageAttachment,
  MessageReaction, MessageReceipt
- safety/moderation: Block, Report, ModerationAction, ModerationAppeal,
  StaffRole, SupportCase
- verification: VerificationRequest, VerificationEvent
- subscriptions/payments: MembershipPlan, PlanEntitlement, Subscription,
  Payment, PaymentEvent, Refund
- notifications: Notification, NotificationPreference, NotificationDelivery
- audit: AuditLog
- analytics: AnalyticsEvent

## Conventions

- `created_at`/`updated_at` on all models; `deleted_at` soft-delete where needed.
- Indexes on foreign keys, status fields, and query paths (e.g. user+created_at).
- Uniqueness enforced in DB (likes, matches, webhook event ids, active consent).
- Check constraints for coordinate ranges, non-negative amounts, status enums.
- PostGIS `PointField`/`Distance` lookups for discovery; GiST indexes on
  geography columns.
