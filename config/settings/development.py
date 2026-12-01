"""Local development settings."""
import os
import sys

os.environ.setdefault("SECRET_KEY", "dev-only-insecure-key-change-me-never-use-in-production")
os.environ.setdefault("DEBUG", "True")

from .base import *  # noqa: E402,F401,F403

DEBUG = True
ALLOWED_HOSTS = sorted(set(ALLOWED_HOSTS) | {"localhost", "127.0.0.1", "testserver"})  # noqa: F405

# The automated test suite must never use real payment or push credentials from .env.
if "test" in sys.argv:
    PAYSTACK_PUBLIC_KEY = PAYSTACK_SECRET_KEY = ""
    VAPID_PUBLIC_KEY = VAPID_PRIVATE_KEY = ""
    EMAIL_BACKEND = "django.core.mail.backends.locmem.EmailBackend"
    BREVO_API_KEY = ""
