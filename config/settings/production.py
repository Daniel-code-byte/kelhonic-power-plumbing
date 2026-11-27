"""Production settings. Requires all secrets in environment variables."""
from django.core.exceptions import ImproperlyConfigured

from .base import *  # noqa: F401,F403
from .base import ALLOWED_HOSTS, DATABASES, SECRET_KEY, env

DEBUG = False

if not SECRET_KEY or SECRET_KEY.startswith("dev-only"):
    raise ImproperlyConfigured("A strong SECRET_KEY must be set in production.")
if not ALLOWED_HOSTS or "*" in ALLOWED_HOSTS:
    raise ImproperlyConfigured("Set ALLOWED_HOSTS to your real domain names (never '*') in production.")
if len(SECRET_KEY) < 50:
    raise ImproperlyConfigured("SECRET_KEY must be at least 50 random characters in production.")
try:
    import argon2  # noqa: F401
except ImportError as exc:  # never silently fall back to a weaker password hasher on the live site
    raise ImproperlyConfigured("argon2-cffi is required in production (pip install -r requirements.txt).") from exc
if DATABASES["default"]["ENGINE"] != "django.db.backends.postgresql":
    raise ImproperlyConfigured("Production must use PostgreSQL (set DATABASE_URL=postgres://...).")

# HTTPS / cookies
SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
SECURE_SSL_REDIRECT = env.bool("SECURE_SSL_REDIRECT", default=True)
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = env.int("SECURE_HSTS_SECONDS", default=31536000)
SECURE_HSTS_INCLUDE_SUBDOMAINS = True
SECURE_HSTS_PRELOAD = True

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage"},
}

# One cache shared by every Gunicorn worker, so rate limits and sign-in lockouts count correctly
# (a per-process memory cache would give each worker its own counters). The table is created by
# `manage.py migrate`. Set CACHE_BACKEND/CACHE_LOCATION to use Redis instead.
if env("CACHE_BACKEND", default="") == "":
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.db.DatabaseCache", "LOCATION": "kp_cache"}}

DATABASES["default"]["CONN_MAX_AGE"] = env.int("CONN_MAX_AGE", default=60)
# Encrypt the database connection. "prefer" works for a database on the same server; set
# DB_SSLMODE=require (or verify-full) when the database is on another machine or a managed service.
DATABASES["default"].setdefault("OPTIONS", {})["sslmode"] = env("DB_SSLMODE", default="prefer")

# The owner account can change everything, so two-step sign-in is required for it on the live site.
OWNER_2FA_REQUIRED = env.bool("OWNER_2FA_REQUIRED", default=True)
