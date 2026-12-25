# Deployment Verification — Real-Connect Backend

Date: 2026-12-18. Environment: macOS, Python 3.12.14 venv, Homebrew
PostgreSQL 17.12 + PostGIS 3.6.4 (port 5433), Homebrew Redis 7.

## Verified

| Component | Command / method | Result |
|---|---|---|
| Django system check (dev) | `manage.py check` (development settings) | PASS — 0 issues |
| Django system check (prod) | `manage.py check --settings=config.settings.production` with required env | PASS — 0 issues (after structlog fix) |
| Staging settings | `manage.py check --settings=config.settings.staging` | PASS |
| Migrations | `manage.py migrate` | All 65 migrations applied cleanly on existing DB |
| Migration drift | `manage.py makemigrations --check --dry-run` | "No changes detected" |
| Test suite | `pytest tests/ -x -q` | **80 passed** |
| Lint | `ruff check apps config integrations tests` | All checks passed |
| OpenAPI schema | `manage.py spectacular --file schema.yml` | 0 errors, 102 operations; 37 request bodies now typed via `serializer_class` |
| PostGIS | `SELECT postgis_version()` on live DB | 3.6 USE_GEOS=1 USE_PROJ=1 USE_STATS=1 |
| Redis | `redis-cli ping` | PONG; Celery app loads (`celery -A config inspect` responds, no workers running) |
| Channels/ASGI | WS tests in `tests/test_messaging.py` (in-memory layer under test; Redis layer configured via `CHANNEL_LAYERS`) | PASS |
| Backup | `./scripts/backup.sh /tmp/rc-backups` (pg_dump 17, custom format) | PASS — 271 KB dump |
| Restore drill | `createdb realconnect_restore_test` + `CREATE EXTENSION postgis` + `./scripts/restore.sh <dump>` | PASS — users/plans/migrations row counts match source; test DB dropped afterwards |
| Celery beat | `django-celery-beat` installed; DatabaseScheduler configured in compose | Config verified; live beat not run (needs worker) |

## Not verified (blockers)

| Item | Status | Action required |
|---|---|---|
| Docker image build | **UNVERIFIED** — Docker daemon not running locally | Start Docker, run `cd backend && docker compose build`, then `docker compose up migrate web celery-worker celery-beat` smoke test |
| docker-compose full stack | Written but never executed | Same as above; compose now includes a `migrate` one-shot service that `web`/workers depend on |
| Stripe test-mode E2E | Webhook path tested with synthetic signed-event payloads at the service layer; real Stripe test-mode checkout not exercised (no keys) | Set `STRIPE_*` test keys and run a checkout→webhook→entitlement cycle |
| Identity/geocoding/IP-geo/email/push providers | Env-gated adapters raise `ProviderNotConfigured`/`PaymentNotConfigured` without keys — verified they never fake success | Provide keys per environment |
| HTTPS/HSTS in production | Settings correct (`SECURE_SSL_REDIRECT`, HSTS, secure cookies) — requires TLS-terminating proxy | Verify at deploy behind load balancer; set `SECURE_PROXY_SSL_HEADER` already configured |

## Operational notes

- `pg_dump`/`pg_restore` client major version must match the server (PG17
  tools required for the PG17 server). The scripts honour `DATABASE_URL` or
  `PG*` env vars; put the right `bin/` dir on `PATH`.
- Backup files are custom-format (`-Fc`); restore uses `--clean --if-exists`.
  Schedule via cron/CI; store off-host.
- `docker-compose.yml` lives in `backend/`; env_file is `backend/.env`
  (copy from `.env.example`).
- Production logging emits JSON via structlog (fixed during audit — previously
  crashed on startup).
