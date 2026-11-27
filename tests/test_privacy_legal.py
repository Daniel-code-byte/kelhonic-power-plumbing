"""Legal pages, data requests, unsubscribe, age confirmation, VAT display and the site audit."""
import json
from datetime import timedelta
from decimal import Decimal
from io import StringIO

from django.core import mail, signing
from django.core.cache import cache
from django.core.management import call_command
from django.template import Context, Template
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.privacy import services
from apps.privacy.models import DataRequest, EmailOptOut
from apps.website.models import ContactMessage, LegalPage

from .test_dashboard import make_user


class LegalPagesTests(TestCase):
    def test_refund_policy_exists_and_is_linked(self):
        page = LegalPage.objects.get(kind="refund")
        self.assertGreater(len(page.body), 1500)
        r = self.client.get(reverse("website:refund"))
        self.assertContains(r, "Payments made in error or twice")
        home = self.client.get(reverse("website:home"))
        self.assertContains(home, reverse("website:refund"))
        self.assertContains(home, reverse("privacy:request"))

    def test_admin_note_hidden_from_public(self):
        r = self.client.get(reverse("website:refund"))
        self.assertNotContains(r, "Administrator note")

    def test_privacy_policy_has_new_sections(self):
        body = LegalPage.objects.get(kind="privacy").body
        for heading in ("## Children", "## Outside services on our website", "## Emails from us"):
            self.assertEqual(body.count(heading), 1, heading)
        self.assertIn("/privacy/request/", body)

    def test_migration_never_duplicates_sections(self):
        import importlib
        from django.apps import apps
        mod = importlib.import_module("apps.website.migrations.0017_legal_refund_and_privacy_sections")
        before = LegalPage.objects.get(kind="privacy").body
        mod.forwards(apps, None)
        self.assertEqual(LegalPage.objects.get(kind="privacy").body, before)

    def test_owner_text_kept(self):
        import importlib
        from django.apps import apps
        page = LegalPage.objects.get(kind="privacy")
        page.body = "## Our own policy\n\nWritten by our lawyer.\n\n## How we protect it\n\nEncryption."
        page.save()
        importlib.import_module("apps.website.migrations.0017_legal_refund_and_privacy_sections").forwards(apps, None)
        body = LegalPage.objects.get(kind="privacy").body
        self.assertTrue(body.startswith("## Our own policy\n\nWritten by our lawyer."))
        self.assertLess(body.index("## Children"), body.index("## How we protect it"))

    def test_kiswahili_title_and_language_note(self):
        r = self.client.get("/sw/refund-policy/")
        self.assertContains(r, "Sera ya Kurejesha Pesa")
        self.assertContains(r, 'lang="en"')

    def test_links_in_policy_text_are_clickable(self):
        r = self.client.get(reverse("website:privacy"))
        self.assertContains(r, 'href="mailto:info@getkelhonic.com"')
        self.assertContains(r, 'href="tel:+254768294026"')
        self.assertContains(r, 'href="/privacy/request/"')


class ContactLinksFilterTests(TestCase):
    def render(self, text):
        return Template("{% load site_tags %}{{ t|contact_links }}").render(Context({"t": text}))

    def test_links_and_escapes(self):
        out = self.render("Email a@b.co or call 0712 345 678 / +234 803 123 4567. <script>x</script> See /verify/.")
        self.assertIn('href="mailto:a@b.co"', out)
        self.assertIn('href="tel:0712345678"', out)
        self.assertIn('href="tel:+2348031234567"', out)
        self.assertIn('href="/verify/"', out)
        self.assertNotIn("<script>", out)


@override_settings(SITE_URL="https://kelhonic.test")
class DataRequestTests(TestCase):
    def setUp(self):
        cache.clear()

    def post(self, **kw):
        data = {"kind": "access", "full_name": "Grace Wanjiru", "email": "Grace@Example.com", "phone": "", "details": "", "website": ""}
        data.update(kw)
        with self.captureOnCommitCallbacks(execute=True):
            return self.client.post(reverse("privacy:request"), data)

    def verify_link(self):
        body = mail.outbox[-1].alternatives[0][0] if mail.outbox[-1].alternatives else mail.outbox[-1].body
        import re
        return re.search(r"https://kelhonic\.test(/privacy/request/confirm/[^\"<\s]+)", body).group(1)

    def test_request_needs_email_confirmation(self):
        r = self.post()
        self.assertRedirects(r, reverse("privacy:request_sent"))
        dr = DataRequest.objects.get()
        self.assertEqual(dr.status, DataRequest.Status.UNVERIFIED)
        self.assertEqual(dr.email, "grace@example.com")
        self.assertIsNone(dr.due_on)
        self.assertEqual(mail.outbox[-1].to, ["grace@example.com"])

    def test_confirming_sets_legal_deadline(self):
        self.post(kind="access")
        r = self.client.get(self.verify_link())
        self.assertContains(r, DataRequest.objects.get().reference)
        dr = DataRequest.objects.get()
        self.assertEqual(dr.status, DataRequest.Status.OPEN)
        self.assertEqual(dr.due_on, timezone.localdate() + timedelta(days=7))

    def test_deletion_deadline_is_14_days(self):
        self.post(kind="deletion")
        self.client.get(self.verify_link())
        self.assertEqual(DataRequest.objects.get().due_on, timezone.localdate() + timedelta(days=14))

    def test_bad_or_expired_link(self):
        r = self.client.get(reverse("privacy:request_verify", args=["nonsense"]))
        self.assertContains(r, "This link has expired", status_code=400)

    def test_honeypot_saves_nothing(self):
        self.post(website="http://spam")
        self.assertEqual(DataRequest.objects.count(), 0)

    def test_find_export_and_anonymise(self):
        ContactMessage.objects.create(full_name="Grace Wanjiru", email="grace@example.com", phone="0712345678",
                                      country="KE", subject="Hi", message="Wiring", ip_address="10.0.0.1")
        ContactMessage.objects.create(full_name="Other", email="other@example.com", country="KE", subject="x", message="y")
        found = services.find("GRACE@example.com")
        self.assertEqual([f[0] for f in found], ["Contact messages"])
        exported = json.loads(services.export("grace@example.com"))
        self.assertEqual(exported["records"]["Contact messages"][0]["full_name"], "Grace Wanjiru")
        self.assertNotIn("ip_address", exported["records"]["Contact messages"][0])
        # phone-only match uses the last 9 digits
        self.assertTrue(services.find("", "+254 712 345 678"))
        done, kept = services.anonymise("grace@example.com")
        msg = ContactMessage.objects.get(subject="Hi")
        self.assertEqual((msg.full_name, msg.email, msg.phone, msg.ip_address), ("Deleted on request", "", "", None))
        self.assertEqual(ContactMessage.objects.get(subject="x").full_name, "Other")
        self.assertTrue(services.opted_out("grace@example.com"))

    def test_staff_page_needs_permission(self):
        dr = DataRequest.objects.create(reference="DR-T1", kind="access", full_name="G", email="g@example.com",
                                        status=DataRequest.Status.OPEN, due_on=timezone.localdate())
        sales = make_user("seller", Role.SALES)
        self.client.force_login(sales)
        self.assertIn(self.client.get(reverse("privacy_dash:list")).status_code, (302, 403))
        boss = make_user("boss", Role.SUPER_ADMIN)
        self.client.force_login(boss)
        self.assertContains(self.client.get(reverse("privacy_dash:list")), "DR-T1")
        self.assertContains(self.client.get(reverse("privacy_dash:detail", args=[dr.public_id])), "g@example.com")

    def test_overdue(self):
        dr = DataRequest(status=DataRequest.Status.OPEN, due_on=timezone.localdate() - timedelta(days=1))
        self.assertTrue(dr.is_overdue)


@override_settings(SITE_URL="https://kelhonic.test")
class UnsubscribeTests(TestCase):
    def url(self, email="a@example.com"):
        return services.unsubscribe_url(email).replace("https://kelhonic.test", "")

    def test_get_only_asks(self):
        r = self.client.get(self.url())
        self.assertContains(r, "Unsubscribe from review requests?")
        self.assertFalse(services.opted_out("a@example.com"))

    def test_post_unsubscribes(self):
        r = self.client.post(self.url("A@Example.com"))
        self.assertContains(r, "You're unsubscribed")
        self.assertTrue(EmailOptOut.objects.filter(email="a@example.com").exists())

    def test_one_click_from_mail_app_without_csrf(self):
        c = self.client_class(enforce_csrf_checks=True)
        r = c.post(self.url(), {"List-Unsubscribe": "One-Click"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(services.opted_out("a@example.com"))

    def test_tampered_token(self):
        r = self.client.get(reverse("privacy:unsubscribe", args=["x" + signing.dumps("a@example.com", salt="other")]))
        self.assertEqual(r.status_code, 404)

    def test_headers(self):
        h = services.list_unsubscribe_headers("a@example.com")
        self.assertTrue(h["List-Unsubscribe"].startswith("<https://kelhonic.test/"))
        self.assertEqual(h["List-Unsubscribe-Post"], "List-Unsubscribe=One-Click")


class AgeConfirmationTests(TestCase):
    def test_registration_requires_age_confirmation(self):
        from apps.portal.forms import RegisterForm
        self.assertIn("age_confirmed", RegisterForm.base_fields)
        self.assertTrue(RegisterForm.base_fields["age_confirmed"].required)

    def test_job_application_requires_age_confirmation(self):
        from apps.careers.forms import JobApplicationForm
        self.assertTrue(JobApplicationForm.base_fields["age_confirmed"].required)

    def test_consent_boxes_link_to_policies(self):
        r = self.client.get(reverse("portal:register"))
        self.assertContains(r, "kp-consent-links")
        self.assertContains(r, reverse("website:privacy"))


class PricingAndNavTests(TestCase):
    def test_plan_price_includes_vat(self):
        from apps.care.models import MaintenancePlan
        from apps.core.models import CountryConfiguration
        ke = CountryConfiguration.objects.get(code="KE")
        ke.default_tax_rate, ke.tax_label = Decimal("16"), "VAT"
        plan = MaintenancePlan(name="Home", price_per_year=Decimal("10000"), country=ke)
        self.assertEqual(plan.price_with_tax, Decimal("10000") * (1 + ke.default_tax_rate / 100))
        self.assertEqual(plan.tax_note, "incl. 16% VAT")

    def test_careers_link_hidden_without_vacancies(self):
        cache.clear()
        r = self.client.get(reverse("website:home"))
        self.assertNotContains(r, f'href="{reverse("careers:list")}"')


class RefundEmailTests(TestCase):
    def test_template_renders(self):
        from django.template.loader import get_template
        self.assertTrue(get_template("emails/refund_completed.html"))


class SiteAuditTests(TestCase):
    def test_audit_passes(self):
        out = StringIO()
        try:
            call_command("site_audit", stdout=out)
        except SystemExit:
            pass
        self.assertIn(" 0 failed.", out.getvalue(), out.getvalue())
