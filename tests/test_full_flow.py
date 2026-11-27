"""Edit / delete coverage, hero pictures, office location and the no-sample-data guarantee."""
import io
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.models import CustomUser, Role
from apps.clients.models import Client
from apps.core.models import CountryConfiguration
from apps.enquiries.models import Enquiry
from apps.finance.services import record_payment
from apps.invoices.models import Invoice, InvoiceItem
from apps.invoices.services import recalculate
from apps.services.models import ServiceCategory
from apps.website.models import PageHero

PW = "Str0ng-Test-Passw0rd!"
TMP = tempfile.mkdtemp()


def jpg():
    buf = io.BytesIO()
    Image.new("RGB", (160, 70), (16, 43, 80)).save(buf, "JPEG")
    return SimpleUploadedFile("hero.jpg", buf.getvalue(), content_type="image/jpeg")


@override_settings(MEDIA_ROOT=TMP, PRIVATE_MEDIA_ROOT=TMP)
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.ke = CountryConfiguration.objects.get(code="KE")
        cls.owner = CustomUser.objects.create_superuser("owner", "o@example.com", PW)
        cls.boss = CustomUser.objects.create_user("boss", "b@example.com", PW, role=Role.objects.get(code=Role.SUPER_ADMIN))
        cls.sales = CustomUser.objects.create_user("sales", "s@example.com", PW, role=Role.objects.get(code=Role.SALES))

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        cache.clear()

    def invoice(self, client, total=Decimal("1000")):
        today = timezone.localdate()
        inv = Invoice.objects.create(client=client, country=self.ke, currency=self.ke.currency, issue_date=today,
                                     due_date=today + timedelta(days=14), status=Invoice.Status.ISSUED)
        InvoiceItem.objects.create(invoice=inv, description="Works", quantity=Decimal("1"), unit_price=total)
        recalculate(inv)
        inv.refresh_from_db()
        return inv


class DeleteTests(Base):
    def test_delete_unlinked_client(self):
        c = Client.objects.create(name="Gone Ltd", email="g@example.com", phone="1", country=self.ke)
        self.client.force_login(self.boss)
        url = reverse("dashboard:delete", args=["client", c.public_id])
        self.assertContains(self.client.get(url), "Delete permanently")
        r = self.client.post(url)
        self.assertRedirects(r, reverse("dashboard:clients"))
        self.assertFalse(Client.objects.filter(pk=c.pk).exists())

    def test_linked_client_is_protected_with_explanation(self):
        c = Client.objects.create(name="Busy Ltd", email="busy@example.com", phone="1", country=self.ke)
        self.invoice(c)
        self.client.force_login(self.owner)
        r = self.client.post(reverse("dashboard:delete", args=["client", c.public_id]), follow=True)
        self.assertContains(r, "still linked to")
        self.assertTrue(Client.objects.filter(pk=c.pk).exists())

    def test_deleting_payment_recalculates_invoice(self):
        c = Client.objects.create(name="Payer", email="p@example.com", phone="1", country=self.ke)
        inv = self.invoice(c)
        p = record_payment(invoice=inv, amount=Decimal("1000"), method="bank_transfer", user=self.owner,
                           payment_date=timezone.localdate(), send_receipt=False)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PAID)
        self.client.force_login(self.owner)
        self.client.post(reverse("dashboard:delete", args=["payment", p.public_id]))
        inv.refresh_from_db()
        self.assertEqual((inv.status, inv.amount_paid), (Invoice.Status.ISSUED, Decimal("0")))

    def test_roles_without_delete_permission_are_refused(self):
        c = Client.objects.create(name="Keep Ltd", email="k@example.com", phone="1", country=self.ke)
        self.client.force_login(self.sales)
        self.assertEqual(self.client.post(reverse("dashboard:delete", args=["client", c.public_id])).status_code, 403)
        self.assertTrue(Client.objects.filter(pk=c.pk).exists())

    def test_cannot_delete_self_or_owner(self):
        self.client.force_login(self.boss)
        self.assertEqual(self.client.get(reverse("dashboard:delete", args=["user", self.boss.public_id])).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard:delete", args=["user", self.owner.public_id])).status_code, 403)

    def test_delete_buttons_render_on_pages(self):
        c = Client.objects.create(name="Btn Ltd", email="btn@example.com", phone="1", country=self.ke)
        self.client.force_login(self.owner)
        url = reverse("dashboard:delete", args=["client", c.public_id])
        self.assertContains(self.client.get(reverse("dashboard:clients_detail", args=[c.public_id])), url)
        self.assertContains(self.client.get(reverse("dashboard:clients_edit", args=[c.public_id])), url)
        self.client.force_login(self.sales)
        self.assertNotContains(self.client.get(reverse("dashboard:clients_detail", args=[c.public_id])), url)


class EditTests(Base):
    def test_edit_enquiry(self):
        from django.core.management import call_command
        call_command("load_initial_content", verbosity=0)
        e = Enquiry.objects.create(full_name="Old Name", email="e@example.com", phone="0700", country="KE", county_state="Samburu", city="Maralal",
                                   project_location="Maralal", project_type="residential",
                                   service=ServiceCategory.objects.first(), description="Need wiring")
        self.client.force_login(self.owner)
        url = reverse("dashboard:enquiries_edit", args=[e.public_id])
        form = self.client.get(url).context["form"]
        data = {k: v for k, v in form.initial.items() if v is not None}
        data.update({"full_name": "New Name", "service": e.service_id, "country": "KE"})
        r = self.client.post(url, data)
        self.assertEqual(r.status_code, 302, r.context and r.context["form"].errors)
        e.refresh_from_db()
        self.assertEqual(e.full_name, "New Name")

    def test_edit_manual_payment_updates_balance(self):
        c = Client.objects.create(name="Edit Pay", email="ep@example.com", phone="1", country=self.ke)
        inv = self.invoice(c)
        p = record_payment(invoice=inv, amount=Decimal("400"), method="bank_transfer", user=self.owner,
                           payment_date=timezone.localdate(), send_receipt=False)
        self.client.force_login(self.owner)
        r = self.client.post(reverse("dashboard:payments_edit", args=[p.public_id]), {
            "amount": "1000", "payment_date": timezone.localdate().isoformat(), "method": "bank_transfer",
            "transaction_reference": "BANK-1", "payer_name": "", "payer_email": "", "payer_phone": "",
            "payer_organisation": "", "payer_tax_pin": "", "notes": "corrected"})
        self.assertEqual(r.status_code, 302)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PAID)


class DjangoAdminCoverageTests(Base):
    def test_owner_can_open_add_and_delete_pages_for_core_records(self):
        self.client.force_login(self.owner)
        base = "/" + settings.ADMIN_URL
        for path in ["invoices/invoice/add/", "finance/payment/add/", "portal/supportticket/", "website/pagehero/add/",
                     "website/teammember/add/", "clients/client/add/", "projects/project/add/"]:
            self.assertEqual(self.client.get(base + path).status_code, 200, path)
        c = Client.objects.create(name="Admin Del", email="ad@example.com", phone="1", country=self.ke)
        inv = self.invoice(c)
        self.assertEqual(self.client.get(base + f"invoices/invoice/{inv.pk}/delete/").status_code, 200)


class HeroAndLocationTests(Base):
    def test_every_public_page_has_a_hero_picture(self):
        for name in ["website:home", "website:about", "website:team", "services:list", "projects:list", "website:industries",
                     "careers:list", "website:contact", "website:faq", "enquiries:request", "pay_invoice", "website:privacy"]:
            html = self.client.get(reverse(name)).content.decode()
            self.assertRegex(html, r"background-image:url\('[^']+\.(jpg|png|jpeg|webp)'\)", name)

    def test_uploaded_hero_replaces_default(self):
        PageHero.objects.create(page="contact", image=jpg())
        html = self.client.get(reverse("website:contact")).content.decode()
        self.assertIn("/media/website/hero/", html)
        self.assertNotIn("images/hero/contact.jpg", html)

    def test_about_shows_nairobi_hq_and_maralal_branch(self):
        r = self.client.get(reverse("website:about"))
        self.assertContains(r, "Nairobi head office")
        self.assertContains(r, "Headquarters")
        self.assertContains(r, "Maralal branch")
        self.assertContains(r, "Near Stabex petrol station, opposite Tower Sacco")
        html = r.content.decode()
        self.assertLess(html.index("Nairobi head office"), html.index("Maralal branch"))
        self.assertNotContains(r, "Office being established")
        self.assertContains(self.client.get(reverse("website:contact")), "Maralal, Samburu County")


class NoSampleDataTests(TestCase):
    def test_fresh_install_contains_no_sample_records(self):
        from django.apps import apps
        for label in ["clients.Client", "enquiries.Enquiry", "projects.Project", "invoices.Invoice", "finance.Payment",
                      "website.TeamMember", "careers.JobVacancy", "website.Testimonial"]:
            self.assertEqual(apps.get_model(label).objects.count(), 0, label)


class FormDetailTests(TestCase):
    def test_website_without_scheme_saved_as_https(self):
        from apps.dashboard.forms_cms import TeamMemberForm
        f = TeamMemberForm(data={"group": "company", "full_name": "Kelhonic Technology", "role": "Co-founding company",
                                 "website_url": "Getkelhonic.com", "order": 0, "is_published": "on", "show_phone": "on"})
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.cleaned_data["website_url"], "https://Getkelhonic.com")

    def test_photo_fields_open_image_picker(self):
        from apps.dashboard.forms_cms import PageHeroForm, TeamMemberForm
        self.assertEqual(TeamMemberForm().fields["photo"].widget.attrs.get("accept"), "image/*")
        self.assertEqual(PageHeroForm().fields["image"].widget.attrs.get("accept"), "image/*")


@override_settings(MEDIA_ROOT=TMP)
class ImageOptimisationTests(TestCase):
    def big_photo(self, size=(4000, 3000), orientation=None, mode="RGB", fmt="JPEG"):
        img = Image.new(mode, size, (200, 120, 40) if mode == "RGB" else (200, 120, 40, 120))
        buf = io.BytesIO()
        kw = {}
        if orientation:
            exif = Image.Exif(); exif[0x0112] = orientation; kw["exif"] = exif.tobytes()
        img.save(buf, fmt, **kw)
        return SimpleUploadedFile(f"phone.{fmt.lower()}", buf.getvalue(), content_type=f"image/{fmt.lower()}")

    def test_upload_is_resized_rotated_and_webp(self):
        from apps.website.models import TeamMember
        m = TeamMember.objects.create(full_name="A", role="B", group="team", photo=self.big_photo(orientation=6))
        self.assertTrue(m.photo.name.endswith(".webp"))
        im = Image.open(m.photo.path)
        self.assertEqual(im.format, "WEBP")
        self.assertLessEqual(max(im.size), 1200)
        self.assertGreater(im.size[1], im.size[0])  # EXIF orientation 6 = rotated: portrait after fixing
        self.assertNotIn("exif", im.info)

    def test_transparent_logo_keeps_alpha(self):
        from apps.website.models import TeamMember
        m = TeamMember.objects.create(full_name="Co", role="Co", group="company", photo=self.big_photo((800, 400), mode="RGBA", fmt="PNG"))
        self.assertEqual(Image.open(m.photo.path).mode, "RGBA")

    def test_existing_file_not_reprocessed(self):
        from apps.website.models import TeamMember
        m = TeamMember.objects.create(full_name="A", role="B", group="team", photo=self.big_photo())
        name = m.photo.name
        m.role = "C"; m.save()
        self.assertEqual(m.photo.name, name)
