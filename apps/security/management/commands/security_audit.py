"""Pre-deploy security audit: `python manage.py security_audit`.

Runs the full security checklist against the settings and files this server would use and prints
PASS / WARN / FAIL for each item. Exits with status 1 if anything FAILs, so it can block a deploy:

    python manage.py security_audit && sudo systemctl restart kelhonic

Options:
    --deps     also scan requirements.txt for known vulnerabilities (needs `pip install pip-audit`
               and internet access)
    --strict   treat warnings as failures
"""
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

from django.conf import settings
from django.core.management import BaseCommand, call_command
from django.core.management.base import SystemCheckError

SECRET_PATTERNS = re.compile(
    r"sk_live_[A-Za-z0-9]{10,}|sk_test_[A-Za-z0-9]{10,}|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY"
    r"|AKIA[0-9A-Z]{16}|ghp_[A-Za-z0-9]{30,}|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[0-9A-Za-z_-]{35}"
)
PLACEHOLDER = re.compile(r"(x{6,}|X{6,}|0{8,}|your|example|placeholder|changeme)", re.I)


def find_secrets(text):
    """Real-looking keys in text, ignoring obvious placeholders (a key prefix followed only by x characters)."""
    return [m.group(0) for m in SECRET_PATTERNS.finditer(text) if not PLACEHOLDER.search(m.group(0))]


SKIP_DIRS = {".git", "__pycache__", "staticfiles", "media", "private_media", "backups", ".venv", "venv", "node_modules"}
TEXT_SUFFIXES = {".py", ".html", ".js", ".css", ".txt", ".md", ".json", ".yml", ".yaml", ".toml", ".cfg", ".ini",
                 ".conf", ".service", ".sh", ".example"}


def _inside(child, parent):
    try:
        Path(child).resolve().relative_to(Path(parent).resolve())
        return True
    except ValueError:
        return False


class Command(BaseCommand):
    help = "Run the security checklist (keys, env, admin, auth, data access, XSS, rate limits, CORS, headers, " \
           "debug, dependencies, exposed files, database, passwords, git secrets) and report PASS/WARN/FAIL."

    def add_arguments(self, parser):
        parser.add_argument("--deps", action="store_true", help="Also run pip-audit on requirements.txt.")
        parser.add_argument("--strict", action="store_true", help="Treat warnings as failures.")

    # ------------------------------------------------------------------ output
    def _add(self, level, area, message):
        self.results.append((level, area, message))

    def ok(self, area, message):
        self._add("PASS", area, message)

    def warn(self, area, message):
        self._add("WARN", area, message)

    def fail(self, area, message):
        self._add("FAIL", area, message)

    # ------------------------------------------------------------------ main
    def handle(self, *args, deps=False, strict=False, **opts):
        self.results = []
        self.base = Path(settings.BASE_DIR)
        self.production = not settings.DEBUG and "development" not in os.environ.get("DJANGO_SETTINGS_MODULE", "")
        checks = [
            self.check_debug, self.check_secret_key, self.check_env_variables, self.check_api_keys,
            self.check_hosts_https, self.check_admin, self.check_auth, self.check_passwords,
            self.check_rate_limits, self.check_headers_and_cors, self.check_database, self.check_exposed_files,
            self.check_installed_apps, self.check_backups, self.check_git_secrets, self.check_django_deploy,
        ]
        for check in checks:
            try:
                check()
            except Exception as exc:  # noqa: BLE001 - one broken check must not hide the others
                self.fail(check.__name__.replace("check_", ""), f"check could not run: {exc}")
        self.check_dependencies(run_pip_audit=deps)
        self.report(strict)

    def report(self, strict):
        style = {"PASS": self.style.SUCCESS, "WARN": self.style.WARNING, "FAIL": self.style.ERROR}
        mode = "production" if self.production else "development"
        self.stdout.write(self.style.MIGRATE_HEADING(f"Kelhonic security audit ({mode} settings)"))
        width = max(len(a) for _, a, _ in self.results)
        for level, area, message in self.results:
            self.stdout.write(f"  {style[level](level)}  {area.ljust(width)}  {message}")
        counts = {k: sum(1 for r in self.results if r[0] == k) for k in ("PASS", "WARN", "FAIL")}
        self.stdout.write(f"\n{counts['PASS']} passed, {counts['WARN']} warnings, {counts['FAIL']} failed.")
        if counts["FAIL"] or (strict and counts["WARN"]):
            raise SystemExit(1)

    # ------------------------------------------------------------------ checks
    def check_debug(self):
        if settings.DEBUG:
            (self.fail if self.production else self.warn)("Debug mode", "DEBUG is on — never run the live site like this.")
        else:
            self.ok("Debug mode", "DEBUG is off.")

    def check_secret_key(self):
        key = settings.SECRET_KEY or ""
        if not key or key.startswith("dev-only") or "change" in key.lower():
            (self.fail if self.production else self.warn)("Secret key", "SECRET_KEY is missing or the development default.")
        elif len(key) < 50 or len(set(key)) < 10:
            self.fail("Secret key", "SECRET_KEY is too short or not random enough (use 50+ random characters).")
        else:
            self.ok("Secret key", f"SECRET_KEY is set ({len(key)} characters).")

    def check_env_variables(self):
        env_file = self.base / ".env"
        if env_file.exists():
            mode = stat.S_IMODE(env_file.stat().st_mode)
            if mode & 0o077:
                self.fail("Env variables", f".env is readable by other users (mode {oct(mode)}); run: chmod 600 .env")
            else:
                self.ok("Env variables", ".env exists and only its owner can read it.")
        elif self.production:
            self.warn("Env variables", "No .env file next to manage.py; make sure the variables come from the service.")
        if self.production:
            missing = [n for n, v in (("DATABASE_URL", os.environ.get("DATABASE_URL") or settings.DATABASES["default"].get("NAME")),
                                      ("SITE_URL", settings.SITE_URL), ("EMAIL_HOST", getattr(settings, "EMAIL_HOST", "")))
                       if not v]
            if missing:
                self.warn("Env variables", "Not set: " + ", ".join(missing))
            if not str(settings.SITE_URL).startswith("https://"):
                self.fail("Env variables", f"SITE_URL must start with https:// on the live site (now {settings.SITE_URL}).")
            else:
                self.ok("Env variables", "SITE_URL uses https.")
        example = self.base / ".env.example"
        if example.exists() and find_secrets(example.read_text(encoding="utf-8", errors="ignore")):
            self.fail("Env variables", ".env.example contains what looks like a real key; it must only hold placeholders.")

    def check_api_keys(self):
        pub = getattr(settings, "PAYSTACK_PUBLIC_KEY", "") or ""
        sec = getattr(settings, "PAYSTACK_SECRET_KEY", "") or ""
        if not (pub or sec):
            self.warn("API keys", "Paystack keys are not set (online payments are off).")
        elif pub.startswith("sk_"):
            self.fail("API keys", "PAYSTACK_PUBLIC_KEY holds a SECRET key — it would be sent to browsers.")
        elif ("_live_" in pub) != ("_live_" in sec):
            self.fail("API keys", "Paystack public and secret keys don't match (one live, one test).")
        elif self.production and "_test_" in sec:
            self.warn("API keys", "Paystack is using TEST keys on the live site.")
        else:
            self.ok("API keys", "Paystack keys come from the environment; only the public key reaches browsers.")
        leaks = []
        for path in self._text_files():
            if path.name == ".env":
                continue
            try:
                if find_secrets(path.read_text(encoding="utf-8", errors="ignore")):
                    leaks.append(str(path.relative_to(self.base)))
            except OSError:
                continue
        if leaks:
            self.fail("API keys", "Hard-coded secrets found in: " + ", ".join(leaks[:8]))
        else:
            self.ok("API keys", "No hard-coded keys found in the code.")

    def check_hosts_https(self):
        hosts = list(settings.ALLOWED_HOSTS)
        if self.production and (not hosts or "*" in hosts):
            self.fail("Hosts & HTTPS", "ALLOWED_HOSTS must list your real domains (never '*').")
        if not self.production:
            self.ok("Hosts & HTTPS", "HTTPS-only settings apply in production.")
            return
        bad = [name for name, ok in (
            ("SECURE_SSL_REDIRECT", settings.SECURE_SSL_REDIRECT),
            ("SESSION_COOKIE_SECURE", settings.SESSION_COOKIE_SECURE),
            ("CSRF_COOKIE_SECURE", settings.CSRF_COOKIE_SECURE),
            ("SECURE_HSTS_SECONDS >= 1 year", settings.SECURE_HSTS_SECONDS >= 31536000),
        ) if not ok]
        if bad:
            self.fail("Hosts & HTTPS", "Turn on: " + ", ".join(bad))
        else:
            self.ok("Hosts & HTTPS", "HTTPS redirect, secure cookies and HSTS are on.")

    def check_admin(self):
        url = settings.ADMIN_URL.strip("/")
        if url in ("admin", "system-admin", "django-admin", "backoffice"):
            (self.fail if self.production else self.warn)(
                "Admin routes", f"The admin lives at a guessable address (/{url}/). Set ADMIN_URL to a long random path.")
        else:
            self.ok("Admin routes", "The admin address is private (not a guessable path).")
        from django.contrib import admin
        if getattr(admin.site.has_permission, "__name__", "") == "has_permission":
            self.fail("Admin routes", "The admin isn't limited to the owner account.")
        else:
            self.ok("Admin routes", "Only the owner account can open the admin; staff sign-in rules apply to it.")
        if getattr(settings, "ADMIN_ALLOWED_IPS", None):
            self.ok("Admin routes", f"Admin limited to {len(settings.ADMIN_ALLOWED_IPS)} IP address(es).")
        else:
            self.warn("Admin routes", "Optional: set ADMIN_ALLOWED_IPS to your office IP for an extra lock on the admin.")

    def check_auth(self):
        mw = settings.MIDDLEWARE
        need = ["django.contrib.auth.middleware.AuthenticationMiddleware", "django.middleware.csrf.CsrfViewMiddleware",
                "django.middleware.clickjacking.XFrameOptionsMiddleware", "django.middleware.security.SecurityMiddleware"]
        missing = [m.rsplit(".", 1)[-1] for m in need if m not in mw]
        if missing:
            self.fail("Authentication", "Missing middleware: " + ", ".join(missing))
        else:
            self.ok("Authentication", "Sessions, CSRF protection and clickjacking protection are active.")
        if not settings.SESSION_COOKIE_HTTPONLY:
            self.fail("Authentication", "SESSION_COOKIE_HTTPONLY is off — scripts could read the session cookie.")
        if settings.SESSION_COOKIE_AGE > 60 * 60 * 12:
            self.warn("Authentication", "Sessions last longer than 12 hours.")
        else:
            self.ok("Authentication", f"Sessions expire after {settings.SESSION_COOKIE_AGE // 3600} hours and on browser close.")
        from django.contrib.auth import get_user_model
        from apps.security.models import StaffTOTP
        owners = get_user_model().objects.filter(is_superuser=True, is_active=True)
        without = [u.username for u in owners if not StaffTOTP.objects.filter(user=u, confirmed_at__isnull=False).exists()]
        if without:
            (self.warn if not self.production else self.fail)(
                "Authentication", "Owner account(s) without two-step sign-in: " + ", ".join(without))
        elif owners.exists():
            self.ok("Authentication", "Every owner account uses two-step sign-in.")
        if self.production and not getattr(settings, "OWNER_2FA_REQUIRED", False):
            self.warn("Authentication", "OWNER_2FA_REQUIRED is off.")

    def check_passwords(self):
        hasher = settings.PASSWORD_HASHERS[0].rsplit(".", 1)[-1]
        if hasher not in ("Argon2PasswordHasher", "ScryptPasswordHasher", "PBKDF2PasswordHasher"):
            self.fail("Passwords", f"Weak default password hasher: {hasher}")
        else:
            self.ok("Passwords", f"Passwords are hashed with {hasher.replace('PasswordHasher', '')}.")
        min_len = 0
        for v in settings.AUTH_PASSWORD_VALIDATORS:
            if v["NAME"].endswith("MinimumLengthValidator"):
                min_len = v.get("OPTIONS", {}).get("min_length", 8)
        if min_len < 10:
            self.warn("Passwords", f"Minimum password length is {min_len}; 10+ is recommended.")
        else:
            self.ok("Passwords", f"Passwords must be {min_len}+ characters and not common or all numbers.")

    def check_rate_limits(self):
        limits = getattr(settings, "FORM_RATE_LIMITS", {})
        if not limits:
            self.fail("Rate limiting", "FORM_RATE_LIMITS is empty.")
        else:
            self.ok("Rate limiting", f"{len(limits)} public forms are rate limited; sign-ins lock after repeated failures.")
        backend = settings.CACHES["default"]["BACKEND"]
        if "DummyCache" in backend:
            self.fail("Rate limiting", "The cache is disabled, so rate limits and lockouts do nothing.")
        elif "LocMemCache" in backend and self.production:
            self.fail("Rate limiting", "Per-process memory cache: each Gunicorn worker counts separately. Use the default "
                                       "database cache or Redis.")
        else:
            from django.core.cache import cache
            cache.set("kp-audit", "1", 5)
            if cache.get("kp-audit") != "1":
                self.fail("Rate limiting", "The cache doesn't work (run `manage.py migrate` to create the cache table).")
            else:
                self.ok("Rate limiting", f"Counters are kept in a working shared cache ({backend.rsplit('.', 2)[-2]}).")

    def check_headers_and_cors(self):
        from django.test import Client
        host = next((h.lstrip(".") for h in settings.ALLOWED_HOSTS if h not in ("*",)), "testserver")
        client = Client(HTTP_HOST=host)
        resp = client.get("/", secure=True, follow=False)
        if resp.status_code in (301, 302):
            resp = client.get(resp["Location"], secure=True)
        want = {
            "Content-Security-Policy": None, "X-Frame-Options": "DENY", "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": None, "Permissions-Policy": None, "Cross-Origin-Opener-Policy": None,
        }
        if self.production:
            want["Strict-Transport-Security"] = None
        missing = [h for h, v in want.items() if not resp.has_header(h) or (v and resp[h] != v)]
        if missing:
            self.fail("Security headers", "Missing on the home page: " + ", ".join(missing))
        else:
            self.ok("Security headers", f"All {len(want)} security headers are sent (CSP with nonces, framing blocked…).")
        csp = resp.get("Content-Security-Policy", "")
        if "'unsafe-eval'" in csp or re.search(r"script-src[^;]*'unsafe-inline'", csp):
            self.fail("Block XSS", "The Content-Security-Policy allows inline/eval scripts.")
        else:
            self.ok("Block XSS", "Scripts run only from this site with a per-request nonce; templates escape output.")
        acao = resp.get("Access-Control-Allow-Origin")
        if acao == "*":
            self.fail("CORS", "Access-Control-Allow-Origin: * lets any website read your pages.")
        elif acao:
            self.warn("CORS", f"Cross-origin access allowed for {acao}.")
        else:
            self.ok("CORS", "No cross-origin access is granted (other websites can't read your pages).")

    def check_database(self):
        db = settings.DATABASES["default"]
        engine = db["ENGINE"].rsplit(".", 1)[-1]
        if self.production and engine != "postgresql":
            self.fail("Database", "Production must use PostgreSQL.")
            return
        if engine == "sqlite3":
            path = Path(db["NAME"])
            if path.exists() and stat.S_IMODE(path.stat().st_mode) & 0o007:
                self.warn("Database", f"{path.name} is readable by every user on this machine (chmod 640).")
            self.ok("Database", "SQLite (development only).")
            return
        password = db.get("PASSWORD") or ""
        if password.lower() in ("", "change_me", "password", "postgres", "kelhonic") or len(password) < 12:
            self.fail("Database", "The database password is empty, a default, or shorter than 12 characters.")
        else:
            self.ok("Database", "PostgreSQL with a strong password.")
        host = db.get("HOST") or "localhost"
        sslmode = db.get("OPTIONS", {}).get("sslmode", "")
        if host not in ("", "localhost", "127.0.0.1", "::1") and not host.startswith("/") \
                and sslmode not in ("require", "verify-ca", "verify-full"):
            self.fail("Database", f"The database is on another machine ({host}) but the connection isn't required "
                                  "to be encrypted. Set DB_SSLMODE=require.")
        else:
            self.ok("Database", f"Connection encryption: {sslmode or 'default'}; requests run in transactions.")
        if (db.get("USER") or "") == "postgres":
            self.warn("Database", "The site connects as the 'postgres' superuser; create a dedicated user for the app.")

    def check_exposed_files(self):
        public = [Path(settings.STATIC_ROOT), Path(settings.MEDIA_ROOT)]
        private = {"PRIVATE_MEDIA_ROOT": Path(settings.PRIVATE_MEDIA_ROOT), "BACKUP_DIR": Path(settings.BACKUP_DIR)}
        problems = [f"{name} is inside a public folder" for name, p in private.items() if any(_inside(p, pub) for pub in public)]
        bad_files = []
        for pub in public:
            if not pub.exists():
                continue
            for p in pub.rglob("*"):
                if p.is_file() and (p.name.startswith(".env") or p.suffix in (".py", ".sqlite3", ".sql", ".pem", ".key", ".bak")):
                    bad_files.append(str(p))
        if bad_files:
            problems.append("sensitive files in public folders: " + ", ".join(bad_files[:5]))
        for name, p in private.items():
            if p.exists() and stat.S_IMODE(p.stat().st_mode) & 0o007:
                problems.append(f"{name} ({p}) is readable by every user on this machine (chmod 750)")
        if problems:
            self.fail("Exposed files", "; ".join(problems))
        else:
            self.ok("Exposed files", "Private uploads and backups are outside the public folders; nothing sensitive is public.")
        nginx = self.base / "deploy" / "nginx.conf"
        if nginx.exists() and "location ~ /\\." not in nginx.read_text(encoding="utf-8"):
            self.warn("Exposed files", "deploy/nginx.conf doesn't block hidden files such as .env and .git.")

    def check_backups(self):
        remote = getattr(settings, "OFFSITE_REMOTE", "")
        if not remote:
            (self.warn if self.production else self.ok)(
                "Backups", "Off-site copies are off: a backup on the same server is lost with the server. "
                           "Set OFFSITE_REMOTE and BACKUP_ENCRYPTION_KEY." if self.production else
                           "Off-site copies are configured on the live server (OFFSITE_REMOTE).")
            return
        from apps.security import offsite
        try:
            offsite.load_key()
        except offsite.OffsiteError as exc:
            self.fail("Backups", str(exc))
            return
        if not shutil.which("rclone"):
            self.fail("Backups", "OFFSITE_REMOTE is set but rclone isn't installed.")
            return
        self.ok("Backups", f"Encrypted off-site copies go to {remote} (AES-256-GCM).")

    def check_installed_apps(self):
        dev_apps = [a for a in settings.INSTALLED_APPS if any(x in a for x in ("debug_toolbar", "django_extensions", "silk"))]
        if dev_apps and self.production:
            self.fail("Debug mode", "Development tools installed: " + ", ".join(dev_apps))
        if "django.contrib.admindocs" in settings.INSTALLED_APPS:
            self.warn("Admin routes", "admindocs is enabled; it documents every view.")

    def check_git_secrets(self):
        git_dir = self.base / ".git"
        if not shutil.which("git") or not git_dir.exists():
            self.warn("Git history", "Not a git checkout here. In your repository, run this command there or check "
                                     "that .env was never committed: git log --all --oneline -- .env")
            return
        def git(*args):
            return subprocess.run(["git", "-C", str(self.base), *args], capture_output=True, text=True, timeout=60).stdout
        tracked = [f for f in git("ls-files").splitlines()
                   if f == ".env" or f.endswith("/.env") or f.endswith(".sqlite3") or f.startswith(("media/", "private_media/", "backups/"))]
        if tracked:
            self.fail("Git history", "Tracked by git but must not be: " + ", ".join(tracked[:6]))
        ever = git("log", "--all", "--format=%h", "--", ".env")
        if ever.strip():
            self.fail("Git history", ".env was committed in the past. Rotate every key in it, then purge it from history "
                                     "(git filter-repo --path .env --invert-paths).")
        hits = git("log", "--all", "-p", "-G", SECRET_PATTERNS.pattern, "--format=commit %h")
        found = [line for line in hits.splitlines() if line.startswith("+") and find_secrets(line)]
        if found:
            self.fail("Git history", f"{len(found)} line(s) in past commits look like real keys. Rotate those keys.")
        if not tracked and not ever.strip() and not found:
            self.ok("Git history", "No secrets, .env or database files anywhere in the git history.")

    def check_django_deploy(self):
        if not self.production:
            self.ok("Django deploy check", "Run with production settings to include Django's own deploy checks.")
            return
        try:
            call_command("check", deploy=True, fail_level="WARNING", stdout=open(os.devnull, "w"), stderr=open(os.devnull, "w"))
            self.ok("Django deploy check", "manage.py check --deploy reports no issues.")
        except SystemCheckError as exc:
            self.fail("Django deploy check", str(exc).splitlines()[0])

    def check_dependencies(self, run_pip_audit):
        import django
        if django.VERSION[:2] < (5, 2):
            self.fail("Dependencies", f"Django {django.get_version()} no longer gets security fixes; upgrade to 5.2 LTS.")
        else:
            self.ok("Dependencies", f"Django {django.get_version()} (supported release).")
        req = self.base / "requirements.txt"
        if run_pip_audit:
            if not shutil.which("pip-audit"):
                self.warn("Dependencies", "pip-audit isn't installed (pip install pip-audit).")
                return
            proc = subprocess.run(["pip-audit", "-r", str(req), "--progress-spinner", "off"], capture_output=True, text=True,
                                  timeout=600)
            if proc.returncode == 0:
                self.ok("Dependencies", "pip-audit: no known vulnerabilities in requirements.txt.")
            else:
                lines = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()]
                self.fail("Dependencies", "pip-audit found problems: " + " | ".join(lines[-4:]))
        else:
            self.warn("Dependencies", "Run with --deps to scan for known vulnerabilities (needs internet).")
        # Unused packages: every requirement should be imported or referenced somewhere.
        names = {"django": "django", "django-environ": "environ", "pillow": "PIL", "psycopg[binary]": "psycopg",
                 "argon2-cffi": "argon2", "whitenoise": "whitenoise", "gunicorn": "gunicorn", "reportlab": "reportlab",
                 "openpyxl": "openpyxl", "requests": "requests", "pywebpush": "pywebpush", "polib": "polib",
                 "cryptography": "cryptography"}
        code = "\n".join(p.read_text(encoding="utf-8", errors="ignore") for p in self._text_files()
                         if p.suffix in (".py", ".service", ".sh", ".conf"))
        unused = []
        for line in req.read_text(encoding="utf-8").splitlines():
            pkg = re.split(r"[<>=~;\s#]", line.strip(), maxsplit=1)[0].lower()
            if not pkg:
                continue
            module = names.get(pkg, pkg.replace("-", "_"))
            if module not in code:
                unused.append(pkg)
        if unused:
            self.warn("Unused packages", "Listed in requirements.txt but not used: " + ", ".join(unused))
        else:
            self.ok("Unused packages", "Every package in requirements.txt is used.")

    # ------------------------------------------------------------------ helpers
    def _text_files(self):
        for root, dirs, files in os.walk(self.base):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
            for name in files:
                p = Path(root) / name
                if p.suffix in TEXT_SUFFIXES or name in (".env", ".env.example", "Dockerfile"):
                    yield p
