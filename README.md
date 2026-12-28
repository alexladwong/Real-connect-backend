# Real-Connect Backend

Django REST and Channels backend for the Real-Connect web and mobile applications.

## Runtime services

Production runs these processes from the same application image:

- **Web / ASGI:** Uvicorn serving HTTP APIs and WebSocket connections.
- **Celery worker:** asynchronous jobs such as notifications and scheduled work.
- **Celery Beat:** periodic task scheduler. Run only one Beat instance for this deployment.
- **PostgreSQL with PostGIS:** primary persistent database.
- **Redis:** Channels layer, Celery broker, and Celery result backend.

The repository's `docker-compose.yml` is a local development stack. It explicitly selects development settings and uses local database credentials; do not use those values as production configuration.

## Required production environment

The production settings fail at startup unless these values are explicitly supplied:

| Variable | Requirement |
| --- | --- |
| `SECRET_KEY` | Unique randomly generated secret, at least 50 characters. Never commit it. |
| `DATABASE_URL` | Production PostgreSQL/PostGIS connection string. |
| `REDIS_URL` | Reachable production Redis connection string. |
| `ALLOWED_HOSTS` | Comma-separated explicit API hostnames; wildcard is rejected. |
| `CORS_ALLOWED_ORIGINS` | Comma-separated deployed frontend origins, including scheme. |

Also configure the production frontend/API URLs, email provider, storage, payment, identity verification, push notification, and AI provider credentials for the features enabled in the release. Use HTTPS origins and secure cookies. Keep `DEBUG=false`; never copy the development values from `.env.example` into production.

For Neon or another provider with pooled and direct PostgreSQL endpoints, use the pooled URL for normal application traffic when recommended by the provider. Run migrations with the direct/unpooled URL by supplying it as `DATABASE_URL` to the one-off migration process.

## Container deployment sequence

1. Provision PostgreSQL with PostGIS and Redis, and configure the required environment variables and secrets.
2. Build and publish the Docker image from this repository.
3. Take and verify a database backup before applying schema changes.
4. Run exactly one release/migration process using the new image:
   `python manage.py migrate --noinput`.
5. Run `python manage.py collectstatic --noinput` as part of the release if the deployment serves Django static assets.
6. Start the web process, at least one Celery worker, and exactly one Celery Beat process.
7. Confirm `/api/v1/health/ready/` returns HTTP 200, then verify API, WebSocket, email, storage, payment callbacks, and background jobs in the deployed environment.

The image defaults to `config.settings.production`. The platform should route external HTTPS traffic to the container's configured listening port. The migration command must complete successfully before web and worker processes receive traffic.

## Operational safeguards

- Do not run migrations concurrently from multiple replicas.
- Keep database backups outside the application container and test restore procedures.
- Use a secret manager or deployment environment settings for credentials.
- Configure HTTPS, trusted proxy handling, CORS, and CSRF origins for the actual deployed domains.
- Configure short-lived TURN credentials for reliable WebRTC connectivity.
- Monitor application errors and background-job failures; configure Sentry if used.
- Run one Celery Beat scheduler to avoid duplicate periodic task execution.

## Local development

Copy `.env.example` to `.env`, review the development-only values, then use Docker Compose:

```bash
docker compose up --build
```

The local API is exposed on port 8000 and the local PostgreSQL service on port 5433. These local defaults are not production credentials.
