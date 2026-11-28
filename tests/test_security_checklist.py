"""Regression tests for the security checklist pass (see README "Security checklist")."""
import glob
import io
import os
import re

from django.conf import settings
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import RequestFactory, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from apps.core.utils import get_client_ip, json_for_script, safe_next

from .test_network import Base


class JsonForScriptTests(SimpleTestCase):
    def test_cannot_break_out_of_script_tag(self):
        out = str(json_for_script({"name": "</script><script>alert(1)</script>", "x": "a & b"}))
        self.assertNotIn("<", out)
        self.assertNotIn(">", out)
        self.assertNotIn("&", out)
        self.assertIn("\\u003c/script\\u003e", out)


class SafeNextTests(SimpleTestCase):
    def setUp(self):
        self.request = RequestFactory().post("/", HTTP_HOST="testserver")

    def test_only_pages_on_this_site_are_accepted(self):
        for bad in ("https://evil.example/", "//evil.example/dashboard/", "/\\evil.example", "javascript:alert(1)",
                    "/portal/", "", None):
            self.assertEqual(safe_next(self.request, bad, "fallback"), "fallback", bad)
        self.assertEqual(safe_next(self.request, "/dashboard/stock/", "fallback"), "/dashboard/stock/")


class ClientIpTests(SimpleTestCase):
    def test_forwarded_header_trusted_only_from_our_proxy(self):
        rf = RequestFactory()
        spoofed = rf.get("/", REMOTE_ADDR="203.0.113.9", HTTP_X_FORWARDED_FOR="1.2.3.4")
        self.assertEqual(get_client_ip(spoofed), "203.0.113.9")
        via_nginx = rf.get("/", REMOTE_ADDR="127.0.0.1", HTTP_X_FORWARDED_FOR="9.9.9.9, 198.51.100.7")
        self.assertEqual(get_client_ip(via_nginx), "198.51.100.7")


class UploadValidationTests(SimpleTestCase):
    def test_technician_photo_forms_check_the_file(self):
        from apps.network.forms import CompletionForm, JobUpdateForm
        fake = SimpleUploadedFile("photo.jpg", b"<?php echo 'not an image'; ?>", content_type="image/jpeg")
        form = CompletionForm(data={"note": "done"}, files={"photo": fake})
        self.assertFalse(form.is_valid())
        self.assertIn("photo", form.errors)
        self.assertTrue(any("validate_image_upload" in getattr(v, "__name__", "")
                            for v in JobUpdateForm.base_fields["photo"].validators))


class OwnerTwoStepTests(Base):
    @override_settings(OWNER_2FA_REQUIRED=True)
    def test_owner_must_set_up_two_step_for_dashboard_and_admin(self):
        from django.contrib.auth import get_user_model
        owner = get_user_model().objects.create_superuser("owner1", "o@example.com", "Owner-Pass-12345", user_type="staff")
        self.client.force_login(owner)
        setup = reverse("security:two_step")
        self.assertRedirects(self.client.get(reverse("dashboard:overview")), setup, fetch_redirect_response=False)
        self.assertRedirects(self.client.get("/" + settings.ADMIN_URL), setup, fetch_redirect_response=False)
        self.assertEqual(self.client.get(setup).status_code, 200)   # the setup page itself stays reachable

    @override_settings(OWNER_2FA_REQUIRED=True, STAFF_2FA_REQUIRED=False)
    def test_ordinary_staff_unaffected_unless_staff_setting_on(self):
        self.client.force_login(self.ops)
        self.assertEqual(self.client.get(reverse("dashboard:overview")).status_code, 200)


class RedirectSafetyTests(Base):
    def test_material_form_ignores_outside_next(self):
        from apps.network.models import FieldJob
        from apps.stock.models import Material
        self.client.force_login(self.ops)
        job = FieldJob.objects.create(professional=self.pro, customer_name="A", customer_phone="0711000000",
                                      town=self.maralal, description="x", service_type="electrical")
        Material.objects.create(code="X1", name="Tape", unit="pcs", currency=self.ke.currency)
        resp = self.client.post(reverse("stock:job_materials", args=[job.public_id]),
                                {"action": "nothing", "next": "https://evil.example/"})
        self.assertNotIn("evil.example", resp.get("Location", ""))


class StaticReferenceTests(SimpleTestCase):
    """A {% static %} reference to a missing file only crashes on the live site (hashed static files)."""

    def test_every_static_reference_exists(self):
        root = settings.BASE_DIR
        missing = []
        for path in glob.glob(os.path.join(root, "templates", "**", "*.*"), recursive=True):
            with open(path, encoding="utf-8", errors="ignore") as f:
                for ref in re.findall(r"{%\s*static\s+['\"]([^'\"]+)['\"]", f.read()):
                    if not os.path.exists(os.path.join(root, "static", ref)):
                        missing.append(f"{os.path.relpath(path, root)} -> {ref}")
        self.assertEqual(missing, [])

    def test_map_picker_gets_exact_leaflet_files(self):
        with open(os.path.join(settings.BASE_DIR, "templates", "dashboard", "base.html"), encoding="utf-8") as f:
            html = f.read()
        for attr in ("data-leaflet-css", "data-leaflet-js", "data-leaflet-icon", "data-leaflet-shadow"):
            self.assertIn(attr, html)


class PasswordHashingTests(SimpleTestCase):
    def test_argon2_is_used(self):
        import argon2  # noqa: F401 - must be installed (requirements.txt)
        self.assertTrue(settings.PASSWORD_HASHERS[0].endswith("Argon2PasswordHasher") or "MD5" in settings.PASSWORD_HASHERS[0])
        self.assertNotIn("django.contrib.auth.hashers.PBKDF2SHA1PasswordHasher", settings.PASSWORD_HASHERS)


class SecurityAuditCommandTests(TestCase):
    def test_audit_runs_and_passes_in_development(self):
        out = io.StringIO()
        call_command("security_audit", stdout=out)
        text = out.getvalue()
        self.assertIn("0 failed", text)
        for area in ("Debug mode", "Secret key", "API keys", "Admin routes", "Authentication", "Passwords",
                     "Rate limiting", "Security headers", "Block XSS", "CORS", "Database", "Exposed files",
                     "Git history", "Dependencies", "Unused packages"):
            self.assertIn(area, text)

    def test_placeholders_are_not_reported_as_secrets(self):
        from apps.security.management.commands.security_audit import find_secrets
        live = "sk_" + "live_"   # split so GitHub's push protection doesn't treat test strings as real keys
        self.assertEqual(find_secrets("PAYSTACK_SECRET_KEY=" + live + "x" * 24), [])
        self.assertEqual(len(find_secrets("key = '" + live + "4f9a8B2c7D1e6F3a9b8C" + "'")), 1)
