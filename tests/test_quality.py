"""Regression tests for the site-wide error sweep: footer, links shown only to people who can open them,
visitor conversions outside a web request, and the offline service worker."""
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from .test_network import Base


class FooterTests(TestCase):
    def test_footer_is_compact_and_credits_parent_company(self):
        html = self.client.get("/").content.decode()
        footer = html[html.index('<footer class="kp-footer"'):]
        self.assertIn("Powered by", footer)
        self.assertIn('href="https://getkelhonic.com"', footer)
        self.assertIn("Kelhonic Technology Company", footer)
        # The old single 16-link "Company" column is split into short groups.
        for heading in ("Services", "Company", "Get help", "Payments", "Contact"):
            self.assertIn(f"<h2>{heading}</h2>", footer)
        self.assertLess(footer.count("<li>"), 30)

    def test_swahili_footer(self):
        html = self.client.get("/sw/").content.decode()
        self.assertIn("Inaendeshwa na", html)


class LinkPermissionTests(Base):
    def setUp(self):
        super().setUp()
        from apps.care import contracts
        from apps.care.models import ContractSite, ServiceContract
        from apps.clients.models import Client
        self.c = Client.objects.create(name="Bursar", email="b@example.com", phone="0722000111", country=self.ke)
        today = timezone.localdate()
        self.k = ServiceContract.objects.create(
            client=self.c, name="School maintenance", scope="Checks", start_date=today, end_date=today + timedelta(days=60),
            billing="1", amount_per_period=Decimal("1000"), visits_per_year=12, response_hours=4, default_professional=self.pro, created_by=self.ops)
        ContractSite.objects.create(contract=self.k, name="Main", town=self.maralal, address="Road")
        contracts.activate(self.k, self.ops)
        contracts.run_daily()

    def test_operations_does_not_see_invoice_links_it_cannot_open(self):
        inv = self.k.billing_runs.get().invoice
        self.client.force_login(self.ops)
        self.assertEqual(self.client.get(reverse("dashboard:invoices_detail", args=[inv.public_id])).status_code, 403)
        html = self.client.get(reverse("contracts:detail", args=[self.k.public_id])).content.decode()
        self.assertIn(inv.number, html)
        self.assertNotIn(reverse("dashboard:invoices_detail", args=[inv.public_id]), html)
        # Finance can open it, so the link is there.
        self.client.force_login(self.finance)
        self.assertEqual(self.client.get(reverse("dashboard:invoices_detail", args=[inv.public_id])).status_code, 200)

    def test_material_forms_hidden_from_view_only_roles(self):
        from apps.network.models import FieldJob
        job = FieldJob.objects.get(source="contract")
        self.client.force_login(self.finance)
        html = self.client.get(reverse("netdash:job", args=[job.public_id])).content.decode()
        self.assertNotIn(reverse("stock:job_materials", args=[job.public_id]), html)
        self.client.force_login(self.ops)
        html = self.client.get(reverse("netdash:job", args=[job.public_id])).content.decode()
        self.assertIn(reverse("stock:job_materials", args=[job.public_id]), html)


class VisitorConversionTests(TestCase):
    def test_conversion_recorded_outside_a_web_request(self):
        from apps.visitors.models import Conversion
        from apps.visitors.tracking import record_conversion
        c = record_conversion("payment")
        self.assertIsNotNone(c)
        self.assertEqual((c.path, c.visitor), ("", ""))
        self.assertEqual(Conversion.objects.count(), 1)


class ServiceWorkerTests(TestCase):
    def test_service_worker_is_resilient(self):
        js = self.client.get("/sw.js").content.decode()
        self.assertIn("res.ok", js)                      # failed responses are never cached
        self.assertIn("FALLBACK_HTML", js)               # never a browser error page when offline
        self.assertIn(".catch(() => null)", js)          # one missing file can't stop installation
        self.assertNotIn("{%", js)
        # Cache name changes automatically when CSS/JS change.
        from django.conf import settings
        self.assertRegex(js, r'const CACHE = "kelhonic-' + settings.PWA_CACHE_VERSION + r'-[0-9a-f]{8}"')
