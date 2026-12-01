"""Fixes found by the full-site cross-check."""
from django.core.management import call_command
from django.test import TestCase, override_settings

from apps.accounts.models import CustomUser, Role

PW = "Str0ng-Test-Passw0rd!"


@override_settings(STAFF_2FA_REQUIRED=False, OWNER_2FA_REQUIRED=False)
class PerformanceGoogleLink(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)

    def test_offices_link_only_for_content_editors(self):
        md = CustomUser.objects.create_user("md", "md@example.com", PW, role=Role.objects.get(code=Role.MANAGING_DIRECTOR))
        self.client.force_login(md)
        h = self.client.get("/dashboard/network/performance/").content.decode()
        self.assertNotIn('href="/dashboard/content/offices/"', h)
        self.assertIn("Ask the owner", h)
        owner = CustomUser.objects.create_superuser("own", "own@example.com", PW)
        self.client.force_login(owner)
        h = self.client.get("/dashboard/network/performance/").content.decode()
        self.assertIn('href="/dashboard/content/offices/"', h)
        self.assertEqual(self.client.get("/dashboard/content/offices/").status_code, 200)
