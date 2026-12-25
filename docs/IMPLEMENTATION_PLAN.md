# Implementation Plan

## Status

All 10 phases implemented. 80 tests pass (`pytest tests/`), `ruff check` is
clean, `makemigrations --check` reports no changes, and the drf-spectacular
OpenAPI schema generates with 0 errors (all endpoints documented).

## Milestones

| Phase | Scope | Status |
|-------|-------|--------|
| 1 | Foundation | Done |
| 2 | Authentication (register, login, email verify, reset, MFA, passkeys, sessions, RBAC) | Done |
| 3 | Profiles + photos | Done |
| 4 | Location intelligence | Done |
| 5 | Discovery + matchmaking | Done |
| 6 | Messaging (REST + WebSocket) | Done |
| 7 | Trust & safety | Done |
| 8 | Subscriptions + payments (Stripe) | Done |
| 9 | Admin API | Done |
| 10 | Production readiness (CI, docs, backups) | Done |

## Local development

```bash
cd backend
python3.12 -m venv .venv
.venv/bin/pip install -r requirements/dev.txt
cp .env.example .env
# Postgres 17 + PostGIS and Redis must be running (see docker-compose.yml
# for the containerised alternative)
.venv/bin/python manage.py migrate
.venv/bin/python manage.py runserver
.venv/bin/pytest
```

## Notes

- Python 3.12 is used for Django 5.2 LTS compatibility (system default is 3.15).
- Local dev currently uses Homebrew `postgresql@17` on port 5433 with the
  PostGIS extension, and Homebrew `redis`. `docker-compose.yml` provides the
  containerised equivalent once the Docker daemon is running.
