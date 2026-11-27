from unittest import mock

from django.conf import settings
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import CustomUser, Role

PW = "Str0ng-Test-Passw0rd!"
ADMIN = "/" + settings.ADMIN_URL


class OwnerAccessTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.owner = CustomUser.objects.create_superuser("owner", "owner@example.com", PW)
        cls.boss = CustomUser.objects.create_user("boss", "boss@example.com", PW, role=Role.objects.get(code=Role.SUPER_ADMIN))

    def setUp(self):
        cache.clear()

    def test_owner_opens_admin(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(ADMIN).status_code, 200)

    def test_dashboard_super_admin_role_is_refused(self):
        self.client.force_login(self.boss)
        r = self.client.get(ADMIN, follow=True)
        self.assertEqual(r.status_code, 403)

    def test_anonymous_goes_to_staff_sign_in(self):
        r = self.client.get(ADMIN, follow=True)
        self.assertEqual(r.redirect_chain[-1][0], f"{reverse('dashboard:login')}?next={ADMIN}")

    def test_sign_in_returns_owner_to_admin(self):
        r = self.client.post(f"{reverse('dashboard:login')}?next={ADMIN}", {"username": "owner", "password": PW})
        self.assertEqual(r.url, ADMIN)

    @override_settings(ADMIN_ALLOWED_IPS=["10.0.0.1"])
    def test_ip_allowlist_hides_admin(self):
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(ADMIN, REMOTE_ADDR="10.9.9.9").status_code, 404)
        self.assertEqual(self.client.get(ADMIN, REMOTE_ADDR="10.0.0.1").status_code, 200)

    def test_staff_cannot_edit_or_deactivate_owner(self):
        self.client.force_login(self.boss)
        self.assertEqual(self.client.get(reverse("dashboard:users_edit", args=[self.owner.public_id])).status_code, 403)
        self.assertEqual(self.client.post(reverse("dashboard:users_toggle", args=[self.owner.public_id])).status_code, 403)
        self.owner.refresh_from_db()
        self.assertTrue(self.owner.is_active)

    def test_owner_buttons_only_for_owner(self):
        self.assertNotContains(self.client.get("/"), "kp-owner-bar")
        self.client.force_login(self.boss)
        self.assertNotContains(self.client.get("/"), "kp-owner-bar")
        self.assertNotContains(self.client.get(reverse("dashboard:overview")), "d-owner-btn")
        self.client.force_login(self.owner)
        self.assertContains(self.client.get("/"), "kp-owner-bar")
        self.assertContains(self.client.get(reverse("dashboard:overview")), "d-owner-btn")

    def test_create_owner_command_revokes_other_superusers(self):
        with mock.patch("getpass.getpass", return_value="An0ther-Str0ng-Pass!"):
            call_command("create_owner", username="daniel", email="d@example.com", verbosity=0)
        d = CustomUser.objects.get(username="daniel")
        self.assertTrue(d.is_superuser and d.is_staff and d.check_password("An0ther-Str0ng-Pass!"))
        self.assertEqual(list(CustomUser.objects.filter(is_superuser=True)), [d])


class InvoicePageMarkupTests(TestCase):
    def test_receipt_dialog_included_once_and_not_in_title(self):
        from pathlib import Path
        src = (Path(settings.BASE_DIR) / "templates/portal/invoice_detail.html").read_text()
        self.assertEqual(src.count("_receipt_modal.html"), 1)
        title_block = src[src.index("{% block title %}"):src.index("{% endblock %}")]
        self.assertNotIn("receipt_modal", title_block)
