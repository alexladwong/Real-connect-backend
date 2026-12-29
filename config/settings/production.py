import os

"""Production settings."""
import structlog

from .base import *  # noqa: F401,F403

DEBUG = False

# Fail closed rather than silently booting production with development defaults.
_REQUIRED_PRODUCTION_ENV = ("SECRET_KEY", "DATABASE_URL", "REDIS_URL", "ALLOWED_HOSTS")
_missing_production_env = [
    name for name in _REQUIRED_PRODUCTION_ENV if not os.environ.get(name, "").strip()
]
if _missing_production_env:
    raise RuntimeError(
        "Missing required production environment variables: "
        + ", ".join(_missing_production_env)
    )

if SECRET_KEY == "dev-insecure-change-me" or len(SECRET_KEY) < 50:  # noqa: F405
    raise RuntimeError("SECRET_KEY must be a unique, randomly generated value of at least 50 characters.")

if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:  # noqa: F405
    raise RuntimeError("ALLOWED_HOSTS must contain explicit production hostnames.")

_database_url = os.environ["DATABASE_URL"].lower()
if "localhost" in _database_url or "127.0.0.1" in _database_url:
    raise RuntimeError("DATABASE_URL must point to the production database, not localhost.")

_redis_url = os.environ["REDIS_URL"].lower()
if "localhost" in _redis_url or "127.0.0.1" in _redis_url:
    raise RuntimeError("REDIS_URL must point to the production Redis service, not localhost.")

if not CORS_ALLOWED_ORIGINS:  # noqa: F405
    raise RuntimeError("CORS_ALLOWED_ORIGINS must include the deployed frontend origin.")

# Build the browser allowlists from the canonical deployment URLs as well as
# explicit environment entries. This prevents a missing/stale CSRF list from
# rejecting the deployed frontend or the API's own canonical Cloud Run origin.
# Only explicit HTTPS origins are added; localhost and malformed values are
# never trusted in production.
from urllib.parse import urlsplit

def _production_https_origin(value):
    parsed = urlsplit((value or "").strip())
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        return None
    return f"https://{parsed.netloc}"

_frontend_origin = _production_https_origin(FRONTEND_URL)  # noqa: F405
_api_origin = _production_https_origin(API_BASE_URL)  # noqa: F405

CORS_ALLOWED_ORIGINS = list(dict.fromkeys(  # noqa: F405
    [*CORS_ALLOWED_ORIGINS, *([_frontend_origin] if _frontend_origin else [])]  # noqa: F405
))
CSRF_TRUSTED_ORIGINS = list(dict.fromkeys(  # noqa: F405
    [
        *CSRF_TRUSTED_ORIGINS,  # noqa: F405
        *CORS_ALLOWED_ORIGINS,  # noqa: F405
        *([_frontend_origin] if _frontend_origin else []),
        *([_api_origin] if _api_origin else []),
    ]
))

SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)  # noqa: F405
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)  # noqa: F405
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
# The web client and API are deployed on separate origins. Cross-site
# session/CSRF cookies must use SameSite=None; CORS and trusted-origin checks
# remain the boundary for credentialed browser requests.
SESSION_COOKIE_SAMESITE = "None"
CSRF_COOKIE_SAMESITE = "None"
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_BROWSER_XSS_FILTER = True
X_FRAME_OPTIONS = "SAMEORIGIN"

if SENTRY_DSN:  # noqa: F405
    import sentry_sdk

    sentry_sdk.init(
        dsn=SENTRY_DSN,  # noqa: F405
        traces_sample_rate=env.float("SENTRY_TRACES_SAMPLE_RATE", default=0.1),  # noqa: F405
        send_default_pii=False,
    )

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {
        "json": {
            "()": "structlog.stdlib.ProcessorFormatter",
            "processor": structlog.processors.JSONRenderer(),
            "foreign_pre_chain": [
                structlog.stdlib.add_logger_name,
                structlog.stdlib.add_log_level,
                structlog.processors.TimeStamper(fmt="iso"),
            ],
        },
    },
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
        },
    },
    "root": {"handlers": ["console"], "level": LOG_LEVEL},  # noqa: F405
    "loggers": {
        "django": {"handlers": ["console"], "level": "WARNING", "propagate": False},
        "apps": {"handlers": ["console"], "level": LOG_LEVEL, "propagate": False},  # noqa: F405
    },
}
