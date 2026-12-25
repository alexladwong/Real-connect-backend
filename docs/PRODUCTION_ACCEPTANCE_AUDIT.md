# Production Acceptance Audit — Real-Connect Backend

Date: 2026-12-18. Auditor: Devin (independent verification pass).
Method: full code inspection of all 16 apps + integrations, settings review,
live test execution, live backup/restore drill, schema generation, lint.

## Verdict

**Conditionally ready.** All defects found during the audit that were safe to
fix have been fixed and the full suite re-verified (80 tests, ruff clean,
0 schema errors). Two items remain open and are tracked below: media/attachment
delivery is not access-controlled (Medium), and the Docker image build is still
unverified because the local Docker daemon is not running (deployment blocker
to confirm before release, not a code defect).

## Defects found and fixed

| # | Severity | Finding | Fix |
|---|----------|---------|-----|
| 1 | Critical | `config/settings/production.py` LOGGING configured `structlog.stdlib.ProcessorFormatter` with no `processor`/`processors`. structlog 25.x raises `TypeError` → `manage.py check`/server **crashes on startup in production**. | Added `JSONRenderer` processor + `foreign_pre_chain`. Verified `manage.py check --settings=config.settings.production` → "no issues". |
| 2 | High | `cancel_subscription` only set the local `cancel_at_period_end` flag and never called Stripe. Users believed they cancelled while Stripe kept billing. | `integrations.payments.cancel_subscription_at_period_end()` added; service propagates to provider first, surfaces provider errors as 400. |
| 3 | High | `checkout.session.completed` activated the subscription regardless of `payment_status`. Async payment methods (bank debit etc.) complete sessions unpaid → premium granted without payment. | Activation now requires `payment_status in ("paid", "no_payment_required")`. `customer.subscription.created/updated` reconstructs the local subscription from Stripe metadata when no record exists (covers deferred activation + event reordering). |
| 4 | High | Entitlement system (`PlanEntitlement`, `user_has_entitlement`) existed but **nothing enforced it** — subscriptions granted no server-side benefit. | Wired enforcement where semantics are defined: travel mode requires `travel_discovery` (Elite), `is_incognito=true` requires `incognito` (Premium+). Remaining entitlement keys documented as gaps in API_CONTRACT_GAPS/this doc. |
| 5 | High | `Profile.is_incognito` was settable but ignored — incognito users still appeared in discovery feeds. | `base_candidate_queryset` now excludes `is_incognito=True`. |
| 6 | Medium | Duplicate `POST /api/v1/location/consent/` violated `unique_active_consent` → unhandled IntegrityError 500. | `get_or_create` on (user, purpose, policy_version, granted, not-revoked). |
| 7 | Medium | `CORS_ALLOWED_ORIGINS` parsed via `env()` → plain string. django-cors-headers does substring `in` checks on strings → origins like `http://localhost:300` could match `http://localhost:3000`. | `env.list(...)`. |
| 8 | Low | `age_max` discovery filter off-by-one: a user exactly `age_max + 1` years old passed the filter (`__gte` boundary). | `date_of_birth__gt` boundary. |

## Verified as correct (no defect)

- **Auth**: Argon2 hashing, email-as-username, UUID public ids, hashed
  single-use email-verification/password-reset tokens (SHA-256, TTL'd),
  TOTP MFA with pending-login state, WebAuthn passkey register/auth
  ceremonies, server-side session records with revocation, login events,
  scoped throttles, custom `AuthBackend` so suspended users reach the
  status-aware permission layer.
- **Object-level authz**: conversations, matches, messages, photos,
  subscriptions, payments all scoped to owner/participant; non-member access
  returns 404 (no existence leak).
- **DB integrity**: unique constraints on swipe pairs, canonical-ordered match
  pairs, blocks, receipts, reactions, consent, payment event ids; check
  constraints (no self-swipe/block, ordered match pair); `transaction.atomic`
  on swipe/match/message/checkout paths; `get_or_create` gives exactly-once
  mutual matches even under concurrent likes.
- **Discovery exclusions**: blocked (both directions), already-swiped,
  already-matched, self, non-ACTIVE/suspended/deleted, non-discoverable,
  non-public, and now incognito users are all excluded; PostGIS `Distance`
  (geography, metres) used for nearby radius with sane fallback to global.
- **Location privacy**: device coords require a granted, unrevoked
  `ConsentRecord`; per-source rate limit; accuracy bounds; detection events
  store coords rounded to ~1 km + hashed IP only; IP fallback stores **no**
  point (city-level only); `TRUSTED_PROXY_COUNT` defaults 0 so XFF is ignored
  unless configured; public APIs return city/region/country only — never
  coordinates; physical location, discovery anchor and travel mode are
  separate models with correct precedence.
- **Messaging**: direct conversations require an active match; block checks
  in both directions at create and send; WS consumer enforces session auth +
  `can_authenticate` + membership at connect, per-connection rate limit,
  origin validation via Channels; receipts/unread counts correct.
- **Payments**: Stripe webhook signature verified via `construct_event`;
  `PaymentEvent.event_id` unique → duplicate deliveries are no-ops;
  processing errors recorded on the event row; refunds restricted to
  finance/admin roles; payment history owner-scoped; no client-trusted
  payment state (all transitions from signed webhooks or provider calls).
- **Admin/audit**: `HasRole` against `StaffRoleAssignment` on every staff
  endpoint; admin mutations write `AuditLog`; support agents cannot suspend
  users; moderators cannot change account status; verification webhook is
  HMAC-verified (rejects when secret unset and DEBUG=False).
- **Infra**: `manage.py check` clean on development/staging/production;
  `makemigrations --check` clean; backup→restore drill into a separate
  database verified end-to-end (see DEPLOYMENT_VERIFICATION.md).

## Open findings (not fixed — see severity rationale)

| # | Severity | Finding | Status |
|---|----------|---------|--------|
| A | Medium | Message attachments and profile photos are served by direct file URL (`obj.file.url`/`image.url`). No authenticated download endpoint or signed URL; `content_type` is client-supplied and the original filename/extension is preserved → MIME/extension spoofing could yield stored-XSS if `/media/` is exposed by the web server. | **Open.** Requires product decision: authenticated download view or signed URLs + extension allowlist. Do not expose `/media/` publicly meanwhile. |
| B | Medium | Nearby discovery ranks candidates by `UserLocation.point` (physical GPS) only; a candidate's travel-mode or manual discovery anchor is ignored for distance, and conversely a user who set a discovery anchor still has physical coords used for others' radius matching. | **Open.** Design decision needed: should candidates' effective discovery point be used? Privacy implications both ways. |
| C | Low | Entitlements `extra_likes` (daily cap), `read_receipts`, `compatibility_insights`, `profile_boost`, `priority_support` remain defined but unenforced — the free-tier like cap is not specified anywhere, so no arbitrary limit was invented. | **Open — product spec needed.** |
| D | Low | WS membership is checked at connect only; a member removed mid-connection keeps sending until reconnect. In-memory per-process rate limiter multiplies limits across workers. | **Open — acceptable for current scale; revisit with Redis-backed limiter and Redis channel-layer revocation.** |
| E | Low | Cosmetic: pytest teardown warning about `test_realconnect` sessions after async WS tests; django-axes backend warning; bandit false positives. | Documented, non-blocking. |
| F | Deployment | Docker image/compose build never executed (daemon unavailable locally). Backup scripts verified against PG17; they require a `pg_dump`/`pg_restore` client matching the server major version. | **Open — run `docker compose build` before release.** |

## Commands run (actual results)

```
.venv/bin/python -m pytest tests/ -x -q        → 80 passed
.venv/bin/ruff check apps config integrations tests → All checks passed
.venv/bin/python manage.py makemigrations --check --dry-run → No changes detected
.venv/bin/python manage.py spectacular --file schema.yml → Errors: 0, Warnings: 110
DJANGO_SETTINGS_MODULE=config.settings.production manage.py check → no issues
./scripts/backup.sh /tmp/rc-backups            → 271 KB custom-format dump
./scripts/restore.sh <dump> → realconnect_restore_test → verified row counts, dropped
```
