"""WSGI entrypoint (used by Gunicorn and production deployments)."""
import os

from django.core.wsgi import get_wsgi_application

# Cloud Run/Gunicorn must boot with hardened production settings by default.
# Local development can still explicitly override DJANGO_SETTINGS_MODULE.
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

application = get_wsgi_application()
