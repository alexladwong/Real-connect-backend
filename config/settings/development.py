"""Development settings."""
from importlib.util import find_spec

from .base import *  # noqa: F401,F403

DEBUG = env.bool("DEBUG", default=True)  # noqa: F405
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "0.0.0.0"])  # noqa: F405

# Copy shared settings collections before adding development-only components.
# The debug toolbar is optional so an environment that accidentally selects
# development settings without installing dev dependencies can still boot.
INSTALLED_APPS = [*INSTALLED_APPS, "django_extensions"]  # noqa: F405
MIDDLEWARE = list(MIDDLEWARE)  # noqa: F405

if DEBUG and find_spec("debug_toolbar") is not None:
    INSTALLED_APPS.append("debug_toolbar")
    MIDDLEWARE.insert(0, "debug_toolbar.middleware.DebugToolbarMiddleware")

INTERNAL_IPS = ["127.0.0.1"]

EMAIL_BACKEND = env(  # noqa: F405
    "EMAIL_BACKEND",
    default="django.core.mail.backends.console.EmailBackend",
)

PROFILE_PHOTO_AUTO_APPROVE = env.bool("PROFILE_PHOTO_AUTO_APPROVE", default=True)  # noqa: F405
