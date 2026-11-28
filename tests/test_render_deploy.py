"""Render deployment: accounts created without a terminal, real visitor IPs behind Render's proxy, host backups."""
import os
from io import StringIO
from unittest import mock

from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings

from apps.accounts.models import CustomUser
from apps.clients.models import Client
from apps.core.utils import get_client_ip

STRONG = "Kp-Render-Test-2026!x"


class OwnerFromEnvTests(TestCase):
    def test_creates_owner_from_environment(self):
        with mock.patch.dict(os.environ, {"OWNER_PASSWORD": STRONG}):
            call_command("create_owner", username="boss", email="boss@example.com", password_env="OWNER_PASSWORD",
                         if_missing=True, stdout=StringIO())
        u = CustomUser.objects.get(username="boss")
        self.assertTrue(u.is_superuser and u.check_password(STRONG))

    def test_if_missing_never_resets_an_existing_password(self):
        with mock.patch.dict(os.environ, {"OWNER_PASSWORD": STRONG}):
            call_command("create_owner", username="boss", email="boss@example.com", password_env="OWNER_PASSWORD",
                         if_missing=True, stdout=StringIO())
        with mock.patch.dict(os.environ, {"OWNER_PASSWORD": "Another-Pass-2026!y"}):
            call_command("create_owner", username="boss", email="boss@example.com", password_env="OWNER_PASSWORD",
                         if_missing=True, stdout=StringIO())
        self.assertTrue(CustomUser.objects.get(username="boss").check_password(STRONG))

    def test_missing_password_skips_quietly(self):
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("OWNER_PASSWORD", None)
            call_command("create_owner", username="boss", email="boss@example.com", password_env="OWNER_PASSWORD",
                         if_missing=True, stdout=StringIO())
        self.assertFalse(CustomUser.objects.filter(username="boss").exists())


class DemoClientTests(TestCase):
    def test_creates_linked_portal_account_once(self):
        with mock.patch.dict(os.environ, {"DEMO_CLIENT_PASSWORD": STRONG}):
            call_command("create_demo_client", email="Demo@Example.com", password_env="DEMO_CLIENT_PASSWORD", stdout=StringIO())
            call_command("create_demo_client", email="demo@example.com", password_env="DEMO_CLIENT_PASSWORD", stdout=StringIO())
        user = CustomUser.objects.get(email="demo@example.com")
        self.assertEqual(user.user_type, CustomUser.UserType.CLIENT)
        self.assertTrue(user.is_active and not user.is_staff)
        self.assertEqual(Client.objects.get(portal_user=user).email, "demo@example.com")
        self.assertEqual(CustomUser.objects.filter(email="demo@example.com").count(), 1)

    def test_can_sign_in_to_portal(self):
        with mock.patch.dict(os.environ, {"DEMO_CLIENT_PASSWORD": STRONG}):
            call_command("create_demo_client", email="demo@example.com", password_env="DEMO_CLIENT_PASSWORD", stdout=StringIO())
        r = self.client.post("/portal/login/", {"username": "demo@example.com", "password": STRONG})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get("/portal/").status_code, 200)


class ProxyIpTests(TestCase):
    def ip(self, remote, xff):
        req = RequestFactory().get("/", REMOTE_ADDR=remote, HTTP_X_FORWARDED_FOR=xff)
        return get_client_ip(req)

    @override_settings(TRUSTED_PROXIES=["10.0.0.0/8"])
    def test_render_load_balancer_is_trusted(self):
        self.assertEqual(self.ip("10.204.3.7", "1.2.3.4, 41.90.1.2"), "41.90.1.2")

    @override_settings(TRUSTED_PROXIES=["10.0.0.0/8"])
    def test_outside_address_cannot_fake_its_ip(self):
        self.assertEqual(self.ip("41.90.1.2", "8.8.8.8"), "41.90.1.2")

    @override_settings(TRUSTED_PROXIES=["127.0.0.1", "::1", ""])
    def test_default_still_works(self):
        self.assertEqual(self.ip("127.0.0.1", "41.90.1.2"), "41.90.1.2")


class HostBackupsTests(TestCase):
    @override_settings(BACKUPS_MANAGED_BY_HOST=True, ALERT_EMAILS=[])
    def test_monitor_does_not_flag_backups(self):
        from apps.security.management.commands.monitor import Command
        problems, notes = Command().checks()
        self.assertFalse([p for p in problems if p[0].startswith("backup")])
        self.assertIn("database backups handled by the host", notes)


class MediaServingTests(TestCase):
    """On Render there is no nginx: with SERVE_MEDIA=True Django serves public uploads, never private ones."""

    def test_public_uploads_served_when_enabled(self):
        import tempfile, importlib
        from pathlib import Path
        from django.urls import clear_url_caches
        with tempfile.TemporaryDirectory() as media, tempfile.TemporaryDirectory() as private:
            (Path(media) / "logos").mkdir()
            (Path(media) / "logos" / "a.txt").write_text("logo")
            (Path(private) / "cv.txt").write_text("secret")
            with override_settings(DEBUG=False, SERVE_MEDIA=True, MEDIA_ROOT=media, PRIVATE_MEDIA_ROOT=private):
                import config.urls
                importlib.reload(config.urls); clear_url_caches()
                try:
                    self.assertEqual(self.client.get("/media/logos/a.txt").status_code, 200)
                    self.assertEqual(self.client.get("/media/cv.txt").status_code, 404)        # private files aren't there
                    c = self.client_class(raise_request_exception=False)
                    self.assertNotEqual(c.get("/media/%2e%2e/cv.txt").status_code, 200)        # no climbing out
                finally:
                    with override_settings(SERVE_MEDIA=False):
                        importlib.reload(config.urls); clear_url_caches()

    def test_free_blueprint_is_free_and_paid_one_kept(self):
        import yaml
        from pathlib import Path
        from django.conf import settings as s
        free = yaml.safe_load((Path(s.BASE_DIR) / "render.yaml").read_text())
        self.assertEqual(free["services"][0]["plan"], "free")
        self.assertEqual(free["databases"][0]["plan"], "free")
        self.assertNotIn("disk", free["services"][0])
        keys = {e["key"] for e in free["services"][0]["envVars"]}
        self.assertTrue({"SERVE_MEDIA", "OWNER_PASSWORD", "PAYSTACK_SECRET_KEY", "ADMIN_URL"} <= keys)
        paid = yaml.safe_load((Path(s.BASE_DIR) / "deploy" / "render.paid.yaml").read_text())
        self.assertEqual(paid["services"][0]["plan"], "starter")


class HealthCheckBehindProxyTests(TestCase):
    @override_settings(ALLOWED_HOSTS=["example.onrender.com"], SECURE_SSL_REDIRECT=True)
    def test_internal_health_check_is_answered(self):
        r = self.client.get("/healthz/", HTTP_HOST="10.201.4.7:10000")   # internal address, plain HTTP
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "ok")

    @override_settings(ALLOWED_HOSTS=["example.onrender.com"], SECURE_SSL_REDIRECT=True)
    def test_other_pages_still_enforce_host_and_https(self):
        c = self.client_class(raise_request_exception=False)
        self.assertEqual(c.get("/", HTTP_HOST="evil.example").status_code, 400)
        self.assertEqual(self.client.get("/", HTTP_HOST="example.onrender.com").status_code, 301)
