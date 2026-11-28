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
