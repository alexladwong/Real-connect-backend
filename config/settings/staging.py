"""Staging settings — production-like with relaxed monitoring."""
from .production import *  # noqa: F401,F403

DEBUG = False
SPECTACULAR_SETTINGS["SERVE_INCLUDE_SCHEMA"] = True  # noqa: F405
