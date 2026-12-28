"""Development settings."""
from .base import *  # noqa: F401,F403

DEBUG = env.bool("DEBUG", default=True)  # noqa: F405
ALLOWED_HOSTS = env.list("ALLOWED_HOSTS", default=["localhost", "127.0.0.1", "0.0.0.0"])  # noqa: F405

# Copy shared settings collections before adding development-only components.
# config.settings.__init__ imports this module even when production.py is selected;
# in-place mutation would leak debug_toolbar into production settings.
INSTALLED_APPS = [*INSTALLED_APPS, "django_extensions", "debug_toolbar"]  # noqa: F405

MIDDLEWARE = ["debug_toolbar.middleware.DebugToolbarMiddleware", *MIDDLEWARE]  # noqa: F405
INTERNAL_IPS = ["127.0.0.1"]

EMAIL_BACKEND = env(  # noqa: F405
    "EMAIL_BACKEND",
    default="django.core.mail.backends.console.EmailBackend",
)

PROFILE_PHOTO_AUTO_APPROVE = env.bool("PROFILE_PHOTO_AUTO_APPROVE", default=True)  # noqa: F405
