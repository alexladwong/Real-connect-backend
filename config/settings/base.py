"""Shared settings for all environments."""
from pathlib import Path

from celery.schedules import crontab

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, ["localhost", "127.0.0.1"]),
    CORS_ALLOWED_ORIGINS=(list, []),
    TRUSTED_PROXY_COUNT=(int, 0),
    IP_GEOLOCATION_ENABLED=(bool, True),
)

environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY", default="dev-insecure-change-me")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")

DJANGO_APPS = [
    "jazzmin",
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",
    "django_filters",
]

THIRD_PARTY_APPS = [
    "rest_framework",
    "drf_spectacular",
    "corsheaders",
    "django_celery_beat",
    "channels",
    "axes",
]

LOCAL_APPS = [
    "apps.common",
    "apps.accounts",
    "apps.profiles",
    "apps.interests",
    "apps.location",
    "apps.discovery",
    "apps.matchmaking",
    "apps.messaging",
    "apps.notifications",
    "apps.verification",
    "apps.subscriptions",
    "apps.payments",
    "apps.wallet",
    "apps.calls",
    "apps.moderation",
    "apps.safety",
    "apps.analytics",
    "apps.audit",
    "apps.ai",
]

INSTALLED_APPS = DJANGO_APPS + THIRD_PARTY_APPS + LOCAL_APPS

# Allow Django admin related-object modals to render in same-origin frames.
# This preserves clickjacking protection against framing by other origins.
X_FRAME_OPTIONS = "SAMEORIGIN"

# Jazzmin — branded Django administration interface.
# Jazzmin — administration aligned with the Next.js frontend design system.
JAZZMIN_SETTINGS = {
    "site_title": "Real-Connect",
    "site_header": "RealConnect",
    "site_brand": "RealConnect",
    "welcome_sign": "Welcome to Real-Connect",
    "copyright": "Real-Connect",
    "site_logo": "realconnect/real-connect-mark.svg",
    "login_logo": "realconnect/real-connect-mark.svg",
    "login_logo_dark": "realconnect/real-connect-mark.svg",
    "site_icon": "realconnect/real-connect-mark.svg",
    "site_logo_classes": "img-fluid",
    "show_sidebar": True,
    "navigation_expanded": False,
    "related_modal_active": True,
    "show_ui_builder": False,
    "changeform_format": "horizontal_tabs",
    "custom_css": "realconnect/admin.css",
    "use_google_fonts_cdn": False,
    "order_with_respect_to": [
        "apps.accounts", "apps.profiles", "apps.discovery", "apps.matchmaking",
        "apps.messaging", "apps.calls", "apps.verification", "apps.safety",
        "apps.moderation", "apps.subscriptions", "apps.payments", "apps.wallet",
        "apps.notifications", "apps.ai", "apps.analytics", "apps.audit",
    ],
}

JAZZMIN_UI_TWEAKS = {
    "navbar_small_text": False,
    "footer_small_text": False,
    "body_small_text": False,
    "brand_small_text": False,
    "brand_colour": "navbar-light",
    "accent": "accent-danger",
    "navbar": "navbar-white navbar-light",
    "no_navbar_border": False,
    "navbar_fixed": True,
    "layout_boxed": False,
    "footer_fixed": False,
    "sidebar_fixed": True,
    "sidebar": "sidebar-dark-primary",
    "sidebar_nav_small_text": False,
    "sidebar_nav_flat_style": False,
    "sidebar_nav_legacy_style": False,
    "sidebar_nav_compact_style": False,
    "sidebar_nav_child_indent": True,
    "sidebar_nav_accordion": True,
    "sidebar_nav_animation_speed": 180,
    "theme": "litera",
    "dark_mode_theme": "darkly",
    "button_classes": {
        "primary": "btn-primary",
        "secondary": "btn-outline-secondary",
        "info": "btn-info",
        "warning": "btn-warning",
        "danger": "btn-danger",
        "success": "btn-success",
    },
    "actions_sticky_top": True,
}


MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "apps.common.middleware.NativeClientCsrfMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "apps.common.middleware.RequestIDMiddleware",
    "axes.middleware.AxesMiddleware",
    "apps.common.middleware.PartitionedCookieMiddleware",
    "apps.common.middleware.LastActiveMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

DATABASES = {
    "default": env.db(
        "DATABASE_URL",
        default="postgres://realconnect:realconnect@localhost:5432/realconnect",
    )
}
DATABASES["default"]["ENGINE"] = "django.contrib.gis.db.backends.postgis"
DATABASES["default"]["CONN_MAX_AGE"] = env.int("DB_CONN_MAX_AGE", default=60)
DATABASES["default"]["CONN_HEALTH_CHECKS"] = True
# Neon: DATABASE_URL is the pooled (-pooler) endpoint for application traffic.
# Run schema changes with the direct endpoint instead:
#   DATABASE_URL="$DATABASE_URL_UNPOOLED" python manage.py migrate

AUTH_USER_MODEL = "accounts.User"

AUTHENTICATION_BACKENDS = [
    "apps.accounts.backends.EmailBackend",
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 12}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
# Project-level assets such as the Jazzmin Real-Connect mark live here.
# This makes "realconnect/real-connect-mark.svg" discoverable by collectstatic.
STATICFILES_DIRS = [BASE_DIR / "static"]
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "apps.common.authentication.NativeClientSessionAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": ("apps.common.permissions.IsActiveAccount",),
    "DEFAULT_PAGINATION_CLASS": "apps.common.pagination.CursorPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": (
        "django_filters.rest_framework.DjangoFilterBackend",
        "rest_framework.filters.OrderingFilter",
        "rest_framework.filters.SearchFilter",
    ),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "apps.common.exceptions.exception_handler",
    "DEFAULT_THROTTLE_CLASSES": (
        "rest_framework.throttling.AnonRateThrottle",
        "rest_framework.throttling.UserRateThrottle",
    ),
    "DEFAULT_THROTTLE_RATES": {
        "anon": "60/minute",
        "user": "300/minute",
        "auth": "10/minute",
        "location": "30/minute",
        "messaging": "120/minute",
        "ai": f"{env.int('AI_RATE_LIMIT_PER_MINUTE', default=20)}/minute",
    },
}

SPECTACULAR_SETTINGS = {
    "TITLE": "Real-Connect API",
    "DESCRIPTION": "International dating and social discovery platform API.",
    "VERSION": "1.0.0",
    "SERVE_INCLUDE_SCHEMA": False,
}

CORS_ALLOWED_ORIGINS = env.list("CORS_ALLOWED_ORIGINS", default=[])
# The web app sends Idempotency-Key on message sends; it must survive preflight.
from corsheaders.defaults import default_headers  # noqa: E402

CORS_ALLOW_HEADERS = env.list(
    "CORS_ALLOW_HEADERS",
    default=[*default_headers, "idempotency-key"],
)
# Cookie-auth POSTs from the web app carry an Origin header; Django's CSRF
# origin check needs the same allowlist or every mutation 403s.
CSRF_TRUSTED_ORIGINS = env.list("CSRF_TRUSTED_ORIGINS", default=CORS_ALLOWED_ORIGINS)
CORS_ALLOW_CREDENTIALS = True
# A public HTTPS frontend (Vercel) calling the local API triggers Chrome's
# Private Network Access preflight. django-cors-headers emits the required
# Access-Control-Allow-Private-Network header when this is enabled.
CORS_ALLOW_PRIVATE_NETWORK = env.bool("CORS_ALLOW_PRIVATE_NETWORK", default=True)

SESSION_COOKIE_HTTPONLY = True
# Configurable for cross-site frontends (e.g. a Vercel deployment calling the
# local API). Cross-site fetch requires SameSite=None + Secure; use the values
# below when the web app and API are on different sites.
SESSION_COOKIE_SAMESITE = env("SESSION_COOKIE_SAMESITE", default="Lax")
CSRF_COOKIE_SAMESITE = env("CSRF_COOKIE_SAMESITE", default="Lax")
SESSION_COOKIE_SECURE = env.bool("SESSION_COOKIE_SECURE", default=False)
CSRF_COOKIE_SECURE = env.bool("CSRF_COOKIE_SECURE", default=False)

# Optional ICE server list (JSON array). Supply TURN credentials in production.
WEBRTC_ICE_SERVERS = env("WEBRTC_ICE_SERVERS", default="")

# Redis / Celery / Channels
REDIS_URL = env("REDIS_URL", default="redis://localhost:6379/0")
CELERY_BROKER_URL = env("CELERY_BROKER_URL", default=REDIS_URL)
CELERY_RESULT_BACKEND = env("CELERY_RESULT_BACKEND", default=REDIS_URL)
CELERY_TASK_SERIALIZER = "json"
CELERY_TASK_ALWAYS_EAGER = env.bool("CELERY_TASK_ALWAYS_EAGER", default=False)
CELERY_TASK_EAGER_PROPAGATES = env.bool("CELERY_TASK_EAGER_PROPAGATES", default=False)
CELERY_RESULT_SERIALIZER = "json"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TIMEZONE = "UTC"
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
CELERY_BEAT_SCHEDULE = {
    "grant-monthly-membership-coin-allowances": {
        "task": "apps.subscriptions.tasks.grant_monthly_membership_coin_allowances",
        "schedule": crontab(day_of_month="1", hour=0, minute=10),
    },
}

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {"hosts": [REDIS_URL]},
    }
}

# Trusted proxies for client IP resolution (comma-separated count handled by middleware)
TRUSTED_PROXY_COUNT = env("TRUSTED_PROXY_COUNT")
IP_GEOLOCATION_ENABLED = env("IP_GEOLOCATION_ENABLED")
IP_GEOLOCATION_PROVIDER = env("IP_GEOLOCATION_PROVIDER", default="maxmind")
MAXMIND_ACCOUNT_ID = env("MAXMIND_ACCOUNT_ID", default="")
MAXMIND_LICENSE_KEY = env("MAXMIND_LICENSE_KEY", default="")
IPINFO_TOKEN = env("IPINFO_TOKEN", default="")

# Geocoding
GEOCODING_PROVIDER = env("GEOCODING_PROVIDER", default="nominatim")
GEOCODING_API_KEY = env("GEOCODING_API_KEY", default="")
GEOCODING_USER_AGENT = env("GEOCODING_USER_AGENT", default="RealConnect/1.0")
GEOCODING_CACHE_TTL = env.int("GEOCODING_CACHE_TTL", default=60 * 60 * 24 * 30)

# Remote photo sources (e.g. UploadThing CDN) — comma-separated host suffixes
PHOTO_REMOTE_ALLOWED_HOSTS = env.list(
    "PHOTO_REMOTE_ALLOWED_HOSTS", default=["ufs.sh", "utfs.io"]
)

# Auto-approve uploaded profile photos (development convenience; keep False in production)
PROFILE_PHOTO_AUTO_APPROVE = env.bool("PROFILE_PHOTO_AUTO_APPROVE", default=False)

# Storage (S3-compatible; local filesystem fallback in development)
USE_S3_STORAGE = env.bool("USE_S3_STORAGE", default=False)
AWS_ACCESS_KEY_ID = env("AWS_ACCESS_KEY_ID", default="")
AWS_SECRET_ACCESS_KEY = env("AWS_SECRET_ACCESS_KEY", default="")
AWS_STORAGE_BUCKET_NAME = env("AWS_STORAGE_BUCKET_NAME", default="")
# Neon Object Storage injects AWS_REGION / AWS_ENDPOINT_URL_S3; the app's own
# AWS_S3_* names still win when both are present.
AWS_S3_REGION_NAME = env("AWS_S3_REGION_NAME", default="") or env("AWS_REGION", default="us-east-1")
AWS_S3_ENDPOINT_URL = env("AWS_S3_ENDPOINT_URL", default="") or env("AWS_ENDPOINT_URL_S3", default="")
AWS_S3_ADDRESSING_STYLE = env(
    "AWS_S3_ADDRESSING_STYLE", default="path" if AWS_S3_ENDPOINT_URL else "auto"
)
AWS_S3_SIGNATURE_VERSION = "s3v4"
AWS_DEFAULT_ACL = None
AWS_QUERYSTRING_AUTH = True
AWS_QUERYSTRING_EXPIRE = env.int("AWS_QUERYSTRING_EXPIRE", default=300)

if USE_S3_STORAGE:
    STORAGES = {
        "default": {"BACKEND": "storages.backends.s3boto3.S3Boto3Storage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }
else:
    STORAGES = {
        "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
        "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
    }

# Email
EMAIL_BACKEND = env(
    "EMAIL_BACKEND",
    default="django.core.mail.backends.console.EmailBackend",
)
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="noreply@real-connect.local")
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env.int("EMAIL_PORT", default=587)
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env.bool("EMAIL_USE_TLS", default=True)
EMAIL_USE_SSL = env.bool("EMAIL_USE_SSL", default=False)

# Identity verification provider
IDENTITY_VERIFICATION_PROVIDER = env("IDENTITY_VERIFICATION_PROVIDER", default="persona")
PERSONA_API_KEY = env("PERSONA_API_KEY", default="")
PERSONA_TEMPLATE_ID = env("PERSONA_TEMPLATE_ID", default="")
SUMSUB_APP_TOKEN = env("SUMSUB_APP_TOKEN", default="")
SUMSUB_SECRET_KEY = env("SUMSUB_SECRET_KEY", default="")
IDENTITY_WEBHOOK_SECRET = env("IDENTITY_WEBHOOK_SECRET", default="")

# Payments
STRIPE_SECRET_KEY = env("STRIPE_SECRET_KEY", default="")
STRIPE_PUBLISHABLE_KEY = env("STRIPE_PUBLISHABLE_KEY", default="")
STRIPE_WEBHOOK_SECRET = env("STRIPE_WEBHOOK_SECRET", default="")
PAYMENT_PROVIDER = env("PAYMENT_PROVIDER", default="stripe")

# GosentePay — Ugandan mobile-money collections (MTN MoMo / Airtel Money) and
# disbursements. API key exchanges for a short-lived bearer token; the secret
# key identifies the merchant on deposit/withdraw requests. Keep both server-side.
GOSENTE_API_KEY = env("GOSENTE_API_KEY", default="")
GOSENTE_SECRET_KEY = env("GOSENTE_SECRET_KEY", default="")
GOSENTE_BASE_URL = env("GOSENTE_BASE_URL", default="https://api.gosentepay.com/v1")
GOSENTE_CALLBACK_URL = env("GOSENTE_CALLBACK_URL", default="")
# USD → UGX conversion used for local mobile-money prices (rounded to UGX 500).
GOSENTE_UGX_PER_USD = env.int("GOSENTE_UGX_PER_USD", default=3800)

# WebRTC ICE servers — JSON list, e.g. [{"urls":"stun:..."},{"urls":"turn:...","username":"...","credential":"..."}]
WEBRTC_ICE_SERVERS = env("WEBRTC_ICE_SERVERS", default="")
GOSENTE_TIMEOUT_SECONDS = env.int("GOSENTE_TIMEOUT_SECONDS", default=30)

# Push notifications
FCM_SERVER_KEY = env("FCM_SERVER_KEY", default="")
APNS_KEY_ID = env("APNS_KEY_ID", default="")
APNS_TEAM_ID = env("APNS_TEAM_ID", default="")
APNS_BUNDLE_ID = env("APNS_BUNDLE_ID", default="")
APNS_PRIVATE_KEY = env("APNS_PRIVATE_KEY", default="")

# Web Push (VAPID) — browser push notifications via service worker
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", default="")
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY", default="")
VAPID_SUBJECT = env("VAPID_SUBJECT", default="mailto:noreply@real-connection.netlify.app")

# Observability
SENTRY_DSN = env("SENTRY_DSN", default="")
LOG_LEVEL = env("LOG_LEVEL", default="INFO")

# Location privacy
LOCATION_UPDATE_MIN_INTERVAL_SECONDS = env.int("LOCATION_UPDATE_MIN_INTERVAL_SECONDS", default=300)
LOCATION_MAX_ACCURACY_METERS = env.int("LOCATION_MAX_ACCURACY_METERS", default=100000)
IP_RETENTION_DAYS = env.int("IP_RETENTION_DAYS", default=30)

# App URLs
# Comma-separated list is allowed for convenience; the FIRST entry is the
# canonical frontend used in emails/links. Order matters — put the
# environment-appropriate URL first.
FRONTEND_URL = env("FRONTEND_URL", default="http://localhost:3000").split(",")[0].strip()
API_BASE_URL = env("API_BASE_URL", default="http://localhost:8000")

# Security feature flags
REQUIRE_MFA_FOR_STAFF = env.bool("REQUIRE_MFA_FOR_STAFF", default=True)
PASSKEY_ENABLED = env.bool("PASSKEY_ENABLED", default=True)

# Google Sign-In (ID-token verification; client ID only, no secret needed)
GOOGLE_CLIENT_ID = env("GOOGLE_CLIENT_ID", default="")

# Neon Auth (Managed Better Auth) — evidence is the short-lived EdDSA JWT. The
# backend verifies it against the branch JWKS before linking/signing in a user.
NEON_AUTH_BASE_URL = env("NEON_AUTH_BASE_URL", default="")
NEON_AUTH_JWKS_URL = env("NEON_AUTH_JWKS_URL", default="")

# Neon AI Gateway — OpenAI-compatible chat completions at <base>/v1.
NEON_AI_GATEWAY_BASE_URL = env("NEON_AI_GATEWAY_BASE_URL", default="")
NEON_AI_GATEWAY_TOKEN = env("NEON_AI_GATEWAY_TOKEN", default="")
NEON_AI_GATEWAY_MODEL = env("NEON_AI_GATEWAY_MODEL", default="gpt-oss-120b")

# AI provider used by the app's AI helpers. "anthropic" calls the Anthropic
# Messages API directly; anything else falls back to the Neon AI Gateway when
# its credentials are present.
AI_PROVIDER = env("AI_PROVIDER", default="")
ANTHROPIC_API_KEY = env("ANTHROPIC_API_KEY", default="")
ANTHROPIC_MODEL = env("ANTHROPIC_MODEL", default="claude-sonnet-4-6")
ANTHROPIC_BASE_URL = env("ANTHROPIC_BASE_URL", default="https://api.anthropic.com")
ANTHROPIC_WORKSPACE_ID = env("ANTHROPIC_WORKSPACE_ID", default="")
# Ordered fallbacks tried if the primary AI provider fails (e.g. credit limit).
# Supported: anthropic, gemini, neon_ai_gateway.
AI_FALLBACK_PROVIDERS = env.list("AI_FALLBACK_PROVIDERS", default=[])
GEMINI_API_KEY = env("GEMINI_API_KEY", default="")
GEMINI_MODEL = env("GEMINI_MODEL", default="gemini-3-flash-preview")
GEMINI_BASE_URL = env("GEMINI_BASE_URL", default="https://generativelanguage.googleapis.com/v1beta")

# AI matchmaker controls: per-request provider timeout, per-user rate limits,
# and optional USD-per-1M-token rates used to estimate usage-event cost.
AI_PROVIDER_TIMEOUT = env.float("AI_PROVIDER_TIMEOUT", default=60.0)
AI_RATE_LIMIT_PER_MINUTE = env.int("AI_RATE_LIMIT_PER_MINUTE", default=20)
AI_DAILY_MESSAGE_LIMIT = env.int("AI_DAILY_MESSAGE_LIMIT", default=60)
AI_MAX_RECOMMENDATIONS = env.int("AI_MAX_RECOMMENDATIONS", default=5)
AI_COST_PER_1M_INPUT_TOKENS = env.float("AI_COST_PER_1M_INPUT_TOKENS", default=0.0)
AI_COST_PER_1M_OUTPUT_TOKENS = env.float("AI_COST_PER_1M_OUTPUT_TOKENS", default=0.0)

# Places provider for AI date planning (google = Places API (New) Text Search).
PLACES_PROVIDER = env("PLACES_PROVIDER", default="")
GOOGLE_PLACES_API_KEY = env("GOOGLE_PLACES_API_KEY", default="")
