"""
Base settings shared by every environment.

All secrets and environment-specific values are read from environment
variables (or a local .env file). Nothing sensitive lives in source code.
"""
from pathlib import Path

import environ

BASE_DIR = Path(__file__).resolve().parent.parent.parent

env = environ.Env(
    DEBUG=(bool, False),
    ALLOWED_HOSTS=(list, []),
    CSRF_TRUSTED_ORIGINS=(list, []),
    EMAIL_PORT=(int, 587),
    EMAIL_USE_TLS=(bool, True),
)
environ.Env.read_env(BASE_DIR / ".env")

SECRET_KEY = env("SECRET_KEY")
DEBUG = env("DEBUG")
ALLOWED_HOSTS = env("ALLOWED_HOSTS")
# Render tells the app its public address; accept it even if ALLOWED_HOSTS wasn't updated for it.
if env("RENDER_EXTERNAL_HOSTNAME", default="") and env("RENDER_EXTERNAL_HOSTNAME", default="") not in ALLOWED_HOSTS:
    ALLOWED_HOSTS = [*ALLOWED_HOSTS, env("RENDER_EXTERNAL_HOSTNAME")]
CSRF_TRUSTED_ORIGINS = env("CSRF_TRUSTED_ORIGINS")

# ---------------------------------------------------------------------------
# Applications
# ---------------------------------------------------------------------------
DJANGO_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.humanize",
    "django.contrib.sitemaps",
]

LOCAL_APPS = [
    "apps.core",
    "apps.accounts",
    "apps.services",
    "apps.projects",
    "apps.website",
    "apps.blog",
    "apps.network",
    "apps.enquiries",
    "apps.careers",
    "apps.notifications",
    "apps.audit",
    "apps.clients",
    "apps.quotations",
    "apps.invoices",
    "apps.finance",
    "apps.employees",
    "apps.portal",
    "apps.reports",
    "apps.dashboard",
    "apps.chatbot",
    "apps.callcenter",
    "apps.care",
    "apps.security",
    "apps.etims",
    "apps.visitors",
    "apps.stock",
    "apps.privacy",
]

INSTALLED_APPS = DJANGO_APPS + LOCAL_APPS

MIDDLEWARE = [
    "apps.security.middleware.HealthCheckMiddleware",   # first: hosting health checks skip host/HTTPS rules
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.SecurityHeadersMiddleware",
    "apps.website.middleware.SeoMiddleware",            # page titles into share tags; noindex on private areas
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "apps.core.middleware.SiteLanguageMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "apps.accounts.middleware.ForcePasswordChangeMiddleware",
    "apps.security.middleware.StaffIdleTimeoutMiddleware",
    "apps.visitors.middleware.VisitorAnalyticsMiddleware",
    "apps.security.middleware.StaffTwoStepRequiredMiddleware",
    "apps.core.middleware.AdminIPAllowlistMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [BASE_DIR / "templates"],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.template.context_processors.i18n",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
                "apps.core.context_processors.site_context",
                "apps.dashboard.context_processors.dashboard_context",
                "apps.core.middleware.csp_nonce",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ---------------------------------------------------------------------------
# Database — PostgreSQL in production, SQLite allowed for local development.
# ---------------------------------------------------------------------------
DATABASES = {
    "default": env.db("DATABASE_URL", default=f"sqlite:///{BASE_DIR / 'db.sqlite3'}")
}
DATABASES["default"]["ATOMIC_REQUESTS"] = True
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# ---------------------------------------------------------------------------
# Authentication
# ---------------------------------------------------------------------------
AUTH_USER_MODEL = "accounts.CustomUser"
AUTHENTICATION_BACKENDS = ["apps.accounts.backends.EmailOrUsernameBackend"]
LOGIN_URL = "dashboard:login"
LOGIN_REDIRECT_URL = "dashboard:overview"
LOGOUT_REDIRECT_URL = "dashboard:login"
LOGIN_MAX_ATTEMPTS = 5          # per username within the window
LOGIN_LOCKOUT_SECONDS = 15 * 60
PASSWORD_RESET_TIMEOUT = 60 * 60 * 2  # reset links valid for 2 hours

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {"NAME": "django.contrib.auth.password_validation.MinimumLengthValidator", "OPTIONS": {"min_length": 10}},
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.ScryptPasswordHasher",
]
try:  # Argon2 is preferred; fall back to PBKDF2 if argon2-cffi is not installed.
    import argon2  # noqa: F401
except ImportError:  # pragma: no cover
    PASSWORD_HASHERS = PASSWORD_HASHERS[1:]

# ---------------------------------------------------------------------------
# Internationalisation
# ---------------------------------------------------------------------------
LANGUAGE_CODE = "en-gb"
# Public pages are available in English (no prefix) and Kiswahili (/sw/...).
# The dashboard, client portal and admin always stay in English.
LANGUAGES = [("en-gb", "English"), ("sw", "Kiswahili")]
LOCALE_PATHS = [BASE_DIR / "locale"]
TIME_ZONE = "Africa/Nairobi"
USE_I18N = True
USE_TZ = True

# ---------------------------------------------------------------------------
# Static & media
# ---------------------------------------------------------------------------
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
STATICFILES_DIRS = [BASE_DIR / "static"]

MEDIA_URL = "/media/"
SERVE_MEDIA = env.bool("SERVE_MEDIA", default=False)   # True where no web server (nginx) serves /media/
MEDIA_ROOT = Path(env("MEDIA_ROOT", default=str(BASE_DIR / "media")))

# Private uploads (CVs, enquiry attachments). NEVER served directly by the
# web server — only through permission-checked views.
PRIVATE_MEDIA_ROOT = Path(env("PRIVATE_MEDIA_ROOT", default=str(BASE_DIR / "private_media")))

STORAGES = {
    "default": {"BACKEND": "django.core.files.storage.FileSystemStorage"},
    "staticfiles": {"BACKEND": "django.contrib.staticfiles.storage.StaticFilesStorage"},
}

# Upload limits (bytes)
MAX_IMAGE_UPLOAD_SIZE = 5 * 1024 * 1024
MAX_DOCUMENT_UPLOAD_SIZE = 10 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 12 * 1024 * 1024
FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
FILE_UPLOAD_PERMISSIONS = 0o640
FILE_UPLOAD_DIRECTORY_PERMISSIONS = 0o750  # upload folders: owner + web server group only

# ---------------------------------------------------------------------------
# Email
# ---------------------------------------------------------------------------
EMAIL_HOST = env("EMAIL_HOST", default="")
EMAIL_PORT = env("EMAIL_PORT")
EMAIL_HOST_USER = env("EMAIL_HOST_USER", default="")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", default="")
EMAIL_USE_TLS = env("EMAIL_USE_TLS")
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", default="no-reply@localhost")
# Brevo's web API (HTTPS) wins when its key is set: Render's free plan blocks SMTP ports,
# so a normal mail server cannot be reached from there. See apps/core/email_backends.py.
BREVO_API_KEY = env("BREVO_API_KEY", default="")
SERVER_EMAIL = env("SERVER_EMAIL", default=DEFAULT_FROM_EMAIL)
EMAIL_ENABLED = bool(BREVO_API_KEY or EMAIL_HOST)
if BREVO_API_KEY:
    EMAIL_BACKEND = "apps.core.email_backends.BrevoEmailBackend"
elif EMAIL_HOST:
    EMAIL_BACKEND = "django.core.mail.backends.smtp.EmailBackend"
else:
    EMAIL_BACKEND = "django.core.mail.backends.console.EmailBackend"
EMAIL_TIMEOUT = 15

# ---------------------------------------------------------------------------
# Cache (used for rate limiting). Use Redis/Memcached in multi-worker prod.
# ---------------------------------------------------------------------------
CACHES = {
    "default": {
        "BACKEND": env("CACHE_BACKEND", default="django.core.cache.backends.locmem.LocMemCache"),
        "LOCATION": env("CACHE_LOCATION", default="kelhonic-default"),
    }
}

# Public form rate limits: (max submissions, window seconds)
# Proxies whose X-Forwarded-For header we trust ("" = Gunicorn unix socket behind Nginx).
TRUSTED_PROXIES = env.list("TRUSTED_PROXIES", default=["127.0.0.1", "::1", ""])

FORM_RATE_LIMITS = {
    "enquiry": (5, 3600),
    "contact": (5, 3600),
    "application": (5, 3600),
    "password_reset": (5, 3600),
    "pay_lookup": (10, 3600),
    "receipt_check": (20, 3600),
    "payment_report": (5, 3600),
    "contact_track": (120, 3600),
    "review": (5, 3600),
    "chatbot": (150, 3600),
    "callback": (5, 3600),
    "jobcard": (30, 3600),
    "quote_sign": (10, 3600),
    "data_request": (5, 3600),
    "job_request": (4, 3600),
    "job_request_poll": (900, 3600),
    "phone_code": (5, 3600),           # sign-in codes requested per connection per hour
    "phone_code_verify": (20, 3600),
    "job_chat": (120, 3600),           # chat messages per connection per hour
}

# ---------------------------------------------------------------------------
# Security defaults (tightened further in production.py)
# ---------------------------------------------------------------------------
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_AGE = 60 * 60 * 8
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
CSRF_COOKIE_HTTPONLY = False
X_FRAME_OPTIONS = "DENY"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "strict-origin-when-cross-origin"

# Public base URL, used in emails and payment callbacks (no trailing slash)
SITE_URL = env("SITE_URL", default="http://localhost:8000")

# Search engines: paste the codes from Google Search Console / Bing Webmaster Tools
# ("HTML tag" method, only the content="..." value).
GOOGLE_SITE_VERIFICATION = env("GOOGLE_SITE_VERIFICATION", default="")
BING_SITE_VERIFICATION = env("BING_SITE_VERIFICATION", default="")

# ---------------------------------------------------------------------------
# Paystack (online payments). Keys come ONLY from the environment.
# ---------------------------------------------------------------------------
PAYSTACK_PUBLIC_KEY = env("PAYSTACK_PUBLIC_KEY", default="")
PAYSTACK_SECRET_KEY = env("PAYSTACK_SECRET_KEY", default="")
PAYSTACK_API_URL = env("PAYSTACK_API_URL", default="https://api.paystack.co")
# Currencies your Paystack account can accept. A Kenyan Paystack business usually accepts KES only;
# NGN needs a Nigerian Paystack account. Set to e.g. "KES" or "KES,NGN".
PAYSTACK_CURRENCIES = [c.strip().upper() for c in env("PAYSTACK_CURRENCIES", default="KES,NGN").split(",") if c.strip()]

PWA_CACHE_VERSION = env("PWA_CACHE_VERSION", default="2026-11-22-network")

# Web push (installable web app notifications). Generate with:
#   python manage.py generate_vapid_keys
VAPID_PUBLIC_KEY = env("VAPID_PUBLIC_KEY", default="")
VAPID_PRIVATE_KEY = env("VAPID_PRIVATE_KEY", default="")
VAPID_CONTACT_EMAIL = env("VAPID_CONTACT_EMAIL", default="support@getkelhonic.com")

# Django's built-in admin is kept as a back-office fallback on a
# non-obvious path. The custom enterprise dashboard lives at /dashboard/.
# Website fields typed without "https://" (e.g. getkelhonic.com) are saved as https links.
FORMS_URLFIELD_ASSUME_HTTPS = True
ADMIN_URL = env("ADMIN_URL", default="system-admin/")
# Optional: only these IP addresses may open the Django admin (comma-separated). Empty = no IP restriction.
ADMIN_ALLOWED_IPS = [ip.strip() for ip in env("ADMIN_ALLOWED_IPS", default="").split(",") if ip.strip()]

MESSAGE_TAGS = {
    10: "secondary",  # debug
    20: "info",
    25: "success",
    30: "warning",
    40: "danger",
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "[{asctime}] {levelname} {name}: {message}", "style": "{"}},
    "handlers": {"console": {"class": "logging.StreamHandler", "formatter": "simple"}},
    "root": {"handlers": ["console"], "level": "INFO"},
    "loggers": {"django.request": {"handlers": ["console"], "level": "WARNING", "propagate": False}},
}


# --- Security and reliability -------------------------------------------------
STAFF_IDLE_TIMEOUT_MINUTES = env.int("STAFF_IDLE_TIMEOUT_MINUTES", default=30)
STAFF_2FA_REQUIRED = env.bool("STAFF_2FA_REQUIRED", default=False)
OWNER_2FA_REQUIRED = env.bool("OWNER_2FA_REQUIRED", default=False)

# Legal deadlines for answering data requests, in days from the person confirming their email.
# Kenya Data Protection (General) Regulations 2021: access 7 days, erasure 14 days, restriction/objection 14 days.
DATA_REQUEST_DAYS = {"access": 7, "correction": 14, "deletion": 14, "objection": 14}

# Alerts (errors, backups, disk) go to ALERT_EMAILS, or to every owner account when it's empty.
ALERT_EMAILS = env.list("ALERT_EMAILS", default=[])
ERROR_ALERT_THRESHOLD = env.int("ERROR_ALERT_THRESHOLD", default=10)   # server errors in 10 minutes
BACKUP_MAX_AGE_HOURS = env.int("BACKUP_MAX_AGE_HOURS", default=36)
# True on hosts that back up the database themselves (e.g. Render PostgreSQL): the monitor then skips its backup checks.
BACKUPS_MANAGED_BY_HOST = env.bool("BACKUPS_MANAGED_BY_HOST", default=False)

# Off-site backups (see apps/security/offsite.py): an rclone remote, e.g. "b2:kelhonic-backups".
OFFSITE_REMOTE = env("OFFSITE_REMOTE", default="")
OFFSITE_KEEP_DAYS = env.int("OFFSITE_KEEP_DAYS", default=90)
BACKUP_ENCRYPTION_KEY = env("BACKUP_ENCRYPTION_KEY", default="")
BACKUP_DIR = env("BACKUP_DIR", default=str(BASE_DIR / "backups"))


# "Request a technician now" (network/dispatch.py)
REQUEST_NOW = {
    "offer_seconds": env.int("REQUEST_OFFER_SECONDS", default=75),   # time each technician has to accept
    "per_round": env.int("REQUEST_OFFERS_PER_ROUND", default=3),     # technicians asked at the same time
    "radii_km": [15, 30, 60, 120],                                     # search distance for each round
    "location_fresh_minutes": 20,                                      # a phone position older than this isn't used
    "near_alert_minutes": 3,                                           # "almost there" alert to the customer
    # Book for later
    "booking_days": 14,                                                # how far ahead customers can book
    "booking_min_hours": 2,                                            # earliest booking: this many hours from now
    "booking_slots": [("08:00", "10:00"), ("10:00", "12:00"), ("12:00", "14:00"), ("14:00", "16:00"), ("16:00", "18:00")],
    "booking_dispatch_hour": 18,                                       # bookings go to technicians at 6 pm the evening before
    "booking_offer_minutes": 30,                                       # time each technician has to accept a booking
    "booking_reminder_minutes": 60,                                    # reminder to technician and customer before the visit
}

# Refer a friend: the new customer's welcome discount, and the same credit for the friend who referred them
# (once the new customer's first job is paid). Amounts are in each country's currency.
REFERRAL_AMOUNTS = {"KE": 200, "NG": 2000}

# Text messages (Africa's Talking). Without AFRICASTALKING_API_KEY nothing is sent (see notifications/sms.py).
SMS = {
    "username": env("AFRICASTALKING_USERNAME", default="sandbox"),
    "api_key": env("AFRICASTALKING_API_KEY", default=""),
    "sender_id": env("AFRICASTALKING_SENDER_ID", default=""),      # approved sender name, e.g. KELHONIC; blank = shared number
    "max_per_number_per_day": env.int("SMS_MAX_PER_NUMBER_PER_DAY", default=8),
}

# M-Pesa B2C payouts to technicians (Safaricom Daraja). Without the keys the "Pay by M-Pesa" button is hidden.
MPESA = {
    "environment": env("MPESA_ENVIRONMENT", default="sandbox"),        # "sandbox" or "production"
    "consumer_key": env("MPESA_CONSUMER_KEY", default=""),
    "consumer_secret": env("MPESA_CONSUMER_SECRET", default=""),
    "shortcode": env("MPESA_B2C_SHORTCODE", default=""),
    "initiator_name": env("MPESA_INITIATOR_NAME", default=""),
    "security_credential": env("MPESA_SECURITY_CREDENTIAL", default=""),
    "callback_secret": env("MPESA_CALLBACK_SECRET", default=""),
}

# Android app (Google Play, Trusted Web Activity): package name and the SHA-256 fingerprint(s) of the signing key.
ANDROID_PACKAGE_NAME = env("ANDROID_PACKAGE_NAME", default="")
ANDROID_SHA256_FINGERPRINTS = [f.strip() for f in env("ANDROID_SHA256_FINGERPRINTS", default="").split(",") if f.strip()]
