"""
Phase 1–2 tests: public pages, quote submission, careers, uploads,
spam protection, project visibility and reference data.
"""
import shutil
import tempfile
from datetime import timedelta

from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.careers.models import JobApplication, JobVacancy
from apps.core.models import CountryConfiguration, WebsiteSetting
from apps.core.validators import validate_attachment_upload, validate_document_upload
from apps.enquiries.models import Enquiry
from apps.notifications.models import Notification
from apps.projects.models import Project
from apps.services.models import ServiceCategory
from apps.website.models import ContactMessage

PDF = b"%PDF-1.4\n%test\n"
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32

TMP = tempfile.mkdtemp()


@override_settings(PRIVATE_MEDIA_ROOT=TMP, MEDIA_ROOT=TMP)
class BaseTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        cls.ke = CountryConfiguration.objects.get(code="KE")
        cls.ng = CountryConfiguration.objects.get(code="NG")
        cls.electrical = ServiceCategory.objects.get(line="electrical")

    def setUp(self):
        cache.clear()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)


class ReferenceDataTests(BaseTest):
    def test_countries_and_currencies(self):
        self.assertEqual(self.ke.currency.code, "KES")
        self.assertEqual(self.ke.currency.symbol, "KSh")
        self.assertEqual(self.ng.currency.code, "NGN")
        self.assertEqual(self.ng.currency.symbol, "₦")

    def test_tax_rates_not_hardcoded(self):
        # Must be configured by an administrator, never preset.
        self.assertEqual(self.ke.default_tax_rate, 0)
        self.assertEqual(self.ng.default_tax_rate, 0)

    def test_all_roles_exist(self):
        self.assertEqual(Role.objects.count(), 8)

    def test_only_four_service_lines(self):
        self.assertEqual(ServiceCategory.objects.count(), 4)
        names = " ".join(ServiceCategory.objects.values_list("name", flat=True)).lower()
        for excluded in ["hvac", "ventilation", "firefighting", "water treatment", "pump"]:
            self.assertNotIn(excluded, names)

    def test_settings_singleton(self):
        a = WebsiteSetting.load()
        a.save()
        self.assertEqual(WebsiteSetting.objects.count(), 1)


class PublicPagesTests(BaseTest):
    def test_pages_render(self):
        for name in ["website:home", "website:about", "services:list", "projects:list", "website:industries",
                     "careers:list", "enquiries:request", "website:contact", "website:faq",
                     "website:privacy", "website:terms"]:
            with self.subTest(name=name):
                self.assertEqual(self.client.get(reverse(name)).status_code, 200)

    def test_service_detail(self):
        r = self.client.get(self.electrical.get_absolute_url())
        self.assertContains(r, "Distribution boards")
        self.assertContains(r, "Request a Quote")

    def test_homepage_empty_projects_state(self):
        r = self.client.get("/")
        self.assertContains(r, "Our project portfolio is being prepared")

    def test_404(self):
        self.assertEqual(self.client.get("/does-not-exist/").status_code, 404)

    def test_staff_link_only_in_footer(self):
        html = self.client.get("/").content.decode()
        nav = html[html.index('<nav class="navbar'):html.index("</nav>")]
        self.assertNotIn("/dashboard/", nav)
        footer = html[html.index('class="kp-footer__bottom"'):]
        self.assertIn('href="/dashboard/login/"', footer)
        self.assertIn('href="/portal/"', footer)


class ProjectVisibilityTests(BaseTest):
    def make(self, **kw):
        defaults = dict(title="Test project", category=self.electrical, country=self.ke, location="Nairobi",
                        description="Desc", is_public=True)
        defaults.update(kw)
        return Project.objects.create(**defaults)

    def test_reference_and_slug_generated(self):
        p = self.make()
        self.assertTrue(p.reference.startswith("KPP-PRJ-"))
        self.assertEqual(p.slug, "test-project")
        self.assertEqual(self.make().slug, "test-project-2")

    def test_only_public_projects_listed(self):
        public = self.make(title="Public one")
        hidden = self.make(title="Hidden one", is_public=False)
        archived = self.make(title="Archived one", is_archived=True)
        r = self.client.get(reverse("projects:list"))
        self.assertContains(r, public.title)
        self.assertNotContains(r, hidden.title)
        self.assertNotContains(r, archived.title)
        self.assertEqual(self.client.get(hidden.get_absolute_url()).status_code, 404)

    def test_filters(self):
        self.make(title="Kenya electrical")
        self.make(title="Nigeria electrical", country=self.ng)
        r = self.client.get(reverse("projects:list") + "?country=NG")
        self.assertContains(r, "Nigeria electrical")
        self.assertNotContains(r, "Kenya electrical")

    def test_client_name_hidden_without_approval(self):
        p = self.make(client_name="Secret Client Ltd")
        self.assertNotContains(self.client.get(p.get_absolute_url()), "Secret Client Ltd")

    @override_settings(DEBUG=False)
    def test_sample_projects_hidden_in_production(self):
        p = self.make(title="Sample thing")
        Project.objects.filter(pk=p.pk).update(is_sample=True)
        self.assertNotContains(self.client.get(reverse("projects:list")), "Sample thing")


class QuoteRequestTests(BaseTest):
    def payload(self, **kw):
        data = {
            "full_name": "Jane Wanjiru", "organisation": "", "email": "jane@example.com", "phone": "+254 700 000 000",
            "country": "KE", "county_state": "Nairobi", "city": "Nairobi", "project_location": "Westlands",
            "project_type": "commercial", "service": self.electrical.pk,
            "description": "Rewiring of a two-storey office building with new distribution boards.",
            "estimated_budget": "", "budget_currency": "", "preferred_start_date": "",
            "preferred_contact_method": "email", "consent": "on", "website": "",
        }
        data.update(kw)
        return data

    def test_valid_submission_creates_enquiry_and_notifies(self):
        admin = CustomUser.objects.create_user("sales", "sales@example.com", "x-StrongPass-123",
                                               role=Role.objects.get(code=Role.SALES))
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("enquiries:request"), self.payload())
        self.assertRedirects(r, reverse("enquiries:received"), fetch_redirect_response=False)
        e = Enquiry.objects.get()
        self.assertTrue(e.reference.startswith("KPP-ENQ-"))
        self.assertEqual(e.status, Enquiry.Status.NEW)
        self.assertTrue(e.consent_given)
        self.assertTrue(Notification.objects.filter(recipient=admin, category="enquiry").exists())
        self.assertTrue(any(e.reference in m.subject for m in mail.outbox))
        # Confirmation page shows the reference once.
        page = self.client.get(reverse("enquiries:received"))
        self.assertContains(page, e.reference)
        self.assertRedirects(self.client.get(reverse("enquiries:received")), reverse("enquiries:request"))

    def test_consent_required(self):
        data = self.payload()
        data.pop("consent")
        self.client.post(reverse("enquiries:request"), data)
        self.assertEqual(Enquiry.objects.count(), 0)

    def test_honeypot_blocks_bots(self):
        self.client.post(reverse("enquiries:request"), self.payload(website="http://spam"))
        self.assertEqual(Enquiry.objects.count(), 0)

    def test_budget_requires_currency(self):
        r = self.client.post(reverse("enquiries:request"), self.payload(estimated_budget="500000"))
        self.assertEqual(Enquiry.objects.count(), 0)
        self.assertContains(r, "Select the currency")

    def test_past_start_date_rejected(self):
        past = (timezone.localdate() - timedelta(days=2)).isoformat()
        self.client.post(reverse("enquiries:request"), self.payload(preferred_start_date=past))
        self.assertEqual(Enquiry.objects.count(), 0)

    def test_valid_attachment_stored_privately(self):
        f = SimpleUploadedFile("plan.pdf", PDF, content_type="application/pdf")
        self.client.post(reverse("enquiries:request"), self.payload(attachment=f))
        e = Enquiry.objects.get()
        self.assertEqual(e.attachment_original_name, "plan.pdf")
        self.assertTrue(e.attachment.name.startswith("enquiries/"))
        self.assertNotIn("plan", e.attachment.name)  # randomised filename
        with self.assertRaises(NotImplementedError):
            e.attachment.url  # no public URL

    def test_disguised_executable_rejected(self):
        f = SimpleUploadedFile("plan.pdf", b"MZ\x90\x00binary", content_type="application/pdf")
        self.client.post(reverse("enquiries:request"), self.payload(attachment=f))
        self.assertEqual(Enquiry.objects.count(), 0)

    @override_settings(FORM_RATE_LIMITS={"enquiry": (2, 3600)})
    def test_rate_limit(self):
        for i in range(3):
            self.client.post(reverse("enquiries:request"), self.payload(email=f"u{i}@example.com"))
        self.assertEqual(Enquiry.objects.count(), 2)

    def test_service_preselected_from_query(self):
        r = self.client.get(reverse("enquiries:request") + f"?service={self.electrical.slug}")
        self.assertEqual(r.context["form"].initial["service"], self.electrical.pk)


class UploadValidatorTests(TestCase):
    def test_extension_whitelist(self):
        with self.assertRaises(ValidationError):
            validate_attachment_upload(SimpleUploadedFile("x.exe", b"MZ", content_type="application/octet-stream"))

    def test_size_limit(self):
        big = SimpleUploadedFile("x.pdf", PDF + b"0" * (11 * 1024 * 1024), content_type="application/pdf")
        with self.assertRaises(ValidationError):
            validate_attachment_upload(big)

    def test_png_ok(self):
        validate_attachment_upload(SimpleUploadedFile("x.png", PNG, content_type="image/png"))

    def test_docx_signature(self):
        validate_document_upload(SimpleUploadedFile("cv.docx", b"PK\x03\x04rest", content_type="application/zip"))
        with self.assertRaises(ValidationError):
            validate_document_upload(SimpleUploadedFile("cv.docx", b"not a zip", content_type="application/zip"))


class CareersTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.vacancy = JobVacancy.objects.create(
            title="Plumbing Technician", country=self.ke, work_location="Nairobi", summary="S",
            description="D", is_published=True, deadline=timezone.localdate() + timedelta(days=10),
        )

    def payload(self, **kw):
        data = {
            "full_name": "John Otieno", "email": "john@example.com", "phone": "0712345678", "country": "KE",
            "professional_experience": "5 years", "qualifications": "Diploma", "cover_letter": "",
            "consent": "on", "age_confirmed": "on", "website": "",
            "cv": SimpleUploadedFile("cv.pdf", PDF, content_type="application/pdf"),
        }
        data.update(kw)
        return data

    def test_listing_shows_open_only(self):
        JobVacancy.objects.create(title="Closed role", country=self.ke, work_location="X", summary="S",
                                  description="D", is_published=True,
                                  deadline=timezone.localdate() - timedelta(days=1))
        r = self.client.get(reverse("careers:list"))
        self.assertContains(r, "Plumbing Technician")
        self.assertNotContains(r, "Closed role")

    def test_application_submitted(self):
        r = self.client.post(self.vacancy.get_absolute_url(), self.payload())
        self.assertEqual(r.status_code, 302)
        app = JobApplication.objects.get()
        self.assertEqual(app.status, JobApplication.Status.RECEIVED)
        self.assertTrue(app.reference.startswith("KPP-APP-"))

    def test_duplicate_application_blocked(self):
        self.client.post(self.vacancy.get_absolute_url(), self.payload())
        self.client.post(self.vacancy.get_absolute_url(), self.payload())
        self.assertEqual(JobApplication.objects.count(), 1)

    def test_cv_required(self):
        data = self.payload()
        data.pop("cv")
        self.client.post(self.vacancy.get_absolute_url(), data)
        self.assertEqual(JobApplication.objects.count(), 0)


class ContactTests(BaseTest):
    def test_contact_message_saved(self):
        r = self.client.post(reverse("website:contact"), {
            "full_name": "A B", "email": "a@example.com", "phone": "", "country": "NG",
            "subject": "Hello", "message": "I need help with my wiring.", "consent": "on", "website": "",
        })
        self.assertRedirects(r, reverse("website:contact"))
        self.assertEqual(ContactMessage.objects.count(), 1)


class NoSampleDataTests(TestCase):
    def test_sample_data_command_removed(self):
        from django.core.management import get_commands
        self.assertNotIn("seed_dev_data", get_commands())


class BrandAssetTests(BaseTest):
    def test_logo_assets_exist_and_are_used(self):
        from django.conf import settings
        img = settings.BASE_DIR / "static" / "images"
        for f in ["mark.svg", "logo.svg", "logo-light.svg", "favicon.svg", "favicon.ico", "logo.png", "logo-light.png",
                  "icons/icon-192.png", "icons/icon-512.png", "icons/icon-maskable-512.png", "icons/apple-touch-icon.png"]:
            self.assertTrue((img / f).exists(), f)
        self.assertContains(self.client.get("/"), "images/logo-light.svg")
        r = self.client.get("/favicon.ico")
        self.assertEqual(r.status_code, 301)
        self.assertTrue(r["Location"].endswith("images/favicon.ico"))
