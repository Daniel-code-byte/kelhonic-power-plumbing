"""Regression tests for the issues found in the full-site audit."""
import uuid
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.test import TestCase
from django.urls import resolve, reverse

from apps.accounts.models import CustomUser, Role
from apps.core.models import WebsiteSetting
from apps.network.models import Region, Town
from apps.website.models import ContactMessage, LegalPage

PW = "Str0ng-Test-Passw0rd!"


class AuditFixes(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        cls.owner = CustomUser.objects.create_superuser("owner", "o@example.com", PW)
        cls.ops = CustomUser.objects.create_user("ops", "ops@example.com", PW, role=Role.objects.get(code=Role.OPERATIONS_MANAGER))

    def test_staff_opening_client_portal_stays_signed_in(self):
        self.client.force_login(self.owner)
        r = self.client.get("/portal/")
        self.assertEqual(r.status_code, 403)
        self.assertContains(r, "This area is for clients", status_code=403)
        self.assertEqual(self.client.get("/dashboard/").status_code, 200)

    def test_every_delete_kind_has_a_working_list_page(self):
        from apps.dashboard.views_delete import _registry
        for kind, (_m, _f, _p, list_url, _l) in _registry().items():
            reverse(list_url)  # raises if broken

    def test_delete_contact_message(self):
        from django.core.exceptions import ObjectDoesNotExist  # noqa: F401
        from apps.core.models import CountryConfiguration
        m = ContactMessage.objects.create(full_name="X", email="x@example.com", country=CountryConfiguration.objects.first().code,
                                          subject="s", message="message body long enough")
        self.client.force_login(self.owner)
        self.assertEqual(self.client.get(f"/dashboard/delete/message/{m.pk}/").status_code, 200)
        self.client.post(f"/dashboard/delete/message/{m.pk}/")
        self.assertFalse(ContactMessage.objects.filter(pk=m.pk).exists())

    def test_editing_a_town_keeps_its_county(self):
        town = Town.objects.get(name="Maralal")
        self.client.force_login(self.owner)
        r = self.client.get(reverse("netdash:town_edit", args=[town.pk]))
        self.assertContains(r, f'<option value="{town.region_id}" selected>')
        r = self.client.post(reverse("netdash:town_edit", args=[town.pk]), {
            "region": town.region_id, "name": "Maralal", "latitude": "1.0967", "longitude": "36.6983"})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(self.client.get(reverse("netdash:region", args=[town.region_id])).status_code, 200)

    def test_new_settings_are_editable(self):
        admin_src = Path(settings.BASE_DIR, "apps/core/admin.py").read_text()
        cms_src = Path(settings.BASE_DIR, "apps/dashboard/forms_cms.py").read_text()
        skip = {"id", "created_at", "updated_at"}
        for f in WebsiteSetting._meta.fields:
            if f.name in skip:
                continue
            self.assertIn(f'"{f.name}"', admin_src, f"{f.name} missing from admin")
            self.assertIn(f'"{f.name}"', cms_src, f"{f.name} missing from dashboard")

    def test_notification_links_resolve(self):
        u = uuid.uuid4()
        for path in [f"/dashboard/invoices/{u}/", f"/dashboard/network/jobs/{u}/", f"/dashboard/field/jobs/{u}/",
                     "/dashboard/network/integrity/", f"/dashboard/careers/applications/{u}/"]:
            resolve(path)

    def test_sitemap_lists_swahili_and_find(self):
        xml = self.client.get("/sitemap.xml").content.decode()
        self.assertIn("/find/", xml)
        self.assertIn("/sw/", xml)
        self.assertIn('hreflang="sw"', xml)

    def test_robots_and_error_pages(self):
        txt = self.client.get("/robots.txt").content.decode()
        self.assertIn("Disallow: /review/", txt)
        for t in ("400.html", "403.html", "404.html", "500.html"):
            self.assertTrue(Path(settings.BASE_DIR, "templates", t).exists(), t)
        self.assertContains(self.client.get("/sw/no-such-page/"), "Ukurasa haukupatikana", status_code=404)

    def test_static_files_have_no_dangling_source_maps(self):
        for f in Path(settings.BASE_DIR, "static", "vendor").rglob("*"):
            if f.suffix in (".js", ".css"):
                self.assertNotIn("sourceMappingURL", f.read_text(errors="ignore"), f.name)

    def test_legal_pages_cover_technicians_and_payments(self):
        self.assertIn("Find a Technician", LegalPage.objects.get(kind="privacy").body)
        self.assertIn("not allowed to collect money", LegalPage.objects.get(kind="terms").body)

    def test_overview_and_report_show_network(self):
        self.client.force_login(self.ops)
        self.assertContains(self.client.get("/dashboard/"), "Field jobs to approve")
        self.assertEqual(self.client.get("/dashboard/reports/network/").status_code, 200)

    def test_every_region_has_towns(self):
        self.assertFalse(Region.objects.filter(towns__isnull=True).exists())
