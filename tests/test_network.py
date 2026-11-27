"""Find a Technician and the money controls behind it."""
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.core.models import CountryConfiguration, WebsiteSetting
from apps.employees.models import Department, Employee
from apps.finance.models import Payment
from apps.finance.services import record_payment
from apps.invoices.models import Invoice
from apps.network import services
from apps.network.models import (ContactEvent, FieldJob, FieldJobItem, PaymentReport, Payout, Professional, ReceiptCheck,
                                 Region, Review, ServiceArea, Town)

PW = "Str0ng-Test-Passw0rd!"
TMP = tempfile.mkdtemp()


def user(username, role=None):
    return CustomUser.objects.create_user(username, f"{username}@example.com", PW,
                                          role=Role.objects.get(code=role) if role else None, first_name=username.title())


@override_settings(MEDIA_ROOT=TMP, PRIVATE_MEDIA_ROOT=TMP)
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        cls.ke = CountryConfiguration.objects.get(code="KE")
        cls.ng = CountryConfiguration.objects.get(code="NG")
        cls.ke.default_tax_rate = Decimal("16")
        cls.ke.save()
        site = WebsiteSetting.load()
        site.receipt_copy_emails = "accounts@getkelhonic.com"
        site.save()
        cls.boss = user("boss", Role.SUPER_ADMIN)
        cls.ops = user("opsman", Role.OPERATIONS_MANAGER)
        cls.finance = user("counter", Role.FINANCE)
        cls.tech_user = user("sparky", Role.ELECTRICAL)
        cls.other_tech = user("sparky2", Role.ELECTRICAL)
        dept = Department.objects.get(code="electrical")
        cls.emp = Employee.objects.create(full_name="Amos Lekuton", phone="0704000000", department=dept, position="Electrician",
                                          country=cls.ke, work_location="Maralal", employment_date=timezone.localdate(),
                                          user=cls.tech_user)
        cls.maralal = Town.objects.get(name="Maralal")
        cls.kitengela = Town.objects.get(name="Kitengela")
        cls.pro = Professional.objects.create(employee=cls.emp, display_name="Amos Lekuton", profession="electrician",
                                              call_phone="+254704000000", whatsapp_phone="254704000000", is_approved=True,
                                              consent_given=True, pay_type="percent", pay_rate=Decimal("30"))
        ServiceArea.objects.create(professional=cls.pro, town=cls.maralal, radius_km=40)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        cache.clear()


class Places(Base):
    def test_every_county_and_state(self):
        self.assertEqual(Region.objects.filter(country=self.ke).count(), 47)
        self.assertEqual(Region.objects.filter(country=self.ng).count(), 37)  # 36 states + FCT
        for name in ["Nairobi", "Kajiado", "Kiambu", "Nakuru", "Mombasa", "Kisumu", "Samburu"]:
            self.assertTrue(Region.objects.filter(country=self.ke, name=name).exists(), name)
        self.assertTrue(Region.objects.filter(country=self.ng, name="Federal Capital Territory").exists())
        self.assertTrue(Town.objects.filter(region__country=self.ng, name="Lekki").exists())

    def test_loading_again_never_duplicates(self):
        from apps.network.places import load
        before = Town.objects.count()
        self.assertEqual(load(), 0)
        self.assertEqual(Town.objects.count(), before)


class Discovery(Base):
    def test_nearby_professional_with_distance(self):
        self.pro.set_status("available")
        h = self.client.get("/find/", {"trade": "electrician", "country": "KE", "town": self.maralal.pk}).content.decode()
        self.assertIn("Amos Lekuton", h)
        self.assertIn("kf-pill--available", h)
        self.assertIn('href="tel:+254704000000"', h)
        self.assertIn(reverse("network:whatsapp", args=[self.pro.slug]), h)
        self.assertNotIn("KES", h.split("kf-results")[1].split("kf-trust")[0])  # no prices on discovery

    def test_far_away_or_wrong_trade_not_shown(self):
        h = self.client.get("/find/", {"trade": "electrician", "town": self.kitengela.pk}).content.decode()
        self.assertNotIn("Amos Lekuton", h)
        self.assertIn("No Kelhonic electrician covers this area yet", h)
        h = self.client.get("/find/", {"trade": "plumber", "town": self.maralal.pk}).content.decode()
        self.assertNotIn("Amos Lekuton", h)

    def test_gps_search_and_approximate_position(self):
        h = self.client.get("/find/", {"trade": "electrician", "lat": "1.10", "lng": "36.70"}).content.decode()
        self.assertIn("Amos Lekuton", h)
        r = services.search(profession="electrician", point=(1.10, 36.70), radius_km=20)
        self.assertEqual(len(r), 1)
        self.assertNotEqual((r[0]["lat"], r[0]["lng"]), self.maralal.point)  # offset, never the exact point
        self.assertLess(r[0]["distance"], 3)

    def test_only_genuine_staff_listed(self):
        for change in [{"is_approved": False}, {"consent_given": False}, {"is_listed": False}]:
            Professional.objects.filter(pk=self.pro.pk).update(**change)
            self.assertEqual(services.search(profession="electrician", point=self.maralal.point), [], change)
            Professional.objects.filter(pk=self.pro.pk).update(is_approved=True, consent_given=True, is_listed=True)
        Employee.objects.filter(pk=self.emp.pk).update(employment_status="exited")
        self.assertEqual(services.search(profession="electrician", point=self.maralal.point), [])
        self.assertEqual(self.client.get(self.pro.get_absolute_url()).status_code, 404)

    def test_status_expires(self):
        self.pro.set_status("available")
        self.assertEqual(self.pro.live_status, "available")
        Professional.objects.filter(pk=self.pro.pk).update(status_set_at=timezone.now() - timedelta(hours=5))
        self.pro.refresh_from_db()
        self.assertEqual(self.pro.live_status, "offline")  # default 4 hours
        h = self.client.get("/find/", {"trade": "electrician", "town": self.maralal.pk, "status": "available"}).content.decode()
        self.assertNotIn("Amos Lekuton", h)

    def test_profile_and_contact_tracking(self):
        r = self.client.get(self.pro.get_absolute_url())
        self.assertContains(r, "Call now")
        self.assertContains(r, "Never pay a technician in cash")
        self.client.get(self.pro.get_absolute_url())  # same visitor, counted once
        self.assertEqual(ContactEvent.objects.filter(kind="view").count(), 1)
        r = self.client.get(reverse("network:whatsapp", args=[self.pro.slug]))
        self.assertTrue(r["Location"].startswith("https://wa.me/254704000000?text="))
        self.client.post(reverse("network:track", args=[self.pro.slug, "call"]))
        self.assertEqual(ContactEvent.objects.filter(kind="whatsapp").count(), 1)
        self.assertEqual(ContactEvent.objects.filter(kind="call").count(), 1)

    def test_swahili_find_page(self):
        h = self.client.get("/sw/find/", {"trade": "electrician", "town": self.maralal.pk}).content.decode()
        self.assertIn("Fundi umeme", h)
        self.assertIn("Amos Lekuton", h)


class MoneyFlow(Base):
    def log_job(self):
        self.client.force_login(self.tech_user)
        r = self.client.post(reverse("netdash:field_job_new"), {
            "service_type": "electrical", "customer_name": "Grace Nashipai", "customer_phone": "0711222333",
            "customer_email": "grace@example.com", "town": self.maralal.pk, "location_detail": "Near Stabex",
            "description": "Sockets not working in two rooms", "assessment": "Faulty breaker",
            "lines-TOTAL_FORMS": "4", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "15",
            "lines-0-description": "Replace breaker", "lines-0-quantity": "1", "lines-0-unit": "pcs", "lines-0-unit_price": "2500",
            "lines-1-description": "Labour", "lines-1-quantity": "1", "lines-1-unit": "lot", "lines-1-unit_price": "1500",
        })
        self.assertEqual(r.status_code, 302, getattr(r, "context", None) and r.context.get("form").errors)
        return FieldJob.objects.get()

    def test_full_cycle_customer_pays_kelhonic_then_technician_is_paid(self):
        job = self.log_job()
        self.assertEqual(job.status, "logged")
        self.assertEqual(job.proposed_total, Decimal("4000"))
        self.assertFalse(job.can_start_work)

        # Technician can't approve their own job or see the office screens
        self.assertEqual(self.client.get(reverse("netdash:job", args=[job.public_id])).status_code, 403)
        self.assertEqual(self.client.get(reverse("netdash:payouts")).status_code, 403)

        # Office approves → quotation + invoice with tax, customer emailed
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            inv = services.approve_job(job, self.ops)
        job.refresh_from_db()
        self.assertEqual(job.status, "approved")
        self.assertEqual(inv.total, Decimal("4640.00"))  # 4000 + 16% VAT
        self.assertEqual(inv.status, Invoice.Status.ISSUED)
        self.assertIn("grace@example.com", [a for m in mail.outbox for a in m.to])
        self.assertIn("Never pay the technician directly", job.quotation.payment_terms)
        self.assertFalse(job.can_start_work)

        # Technician page shows the WhatsApp payment link, not "start work"
        self.client.force_login(self.tech_user)
        h = self.client.get(reverse("netdash:field_job", args=[job.public_id])).content.decode()
        self.assertIn("Send payment link on WhatsApp", h)
        self.assertIn("wa.me/254711222333", h)
        self.assertNotIn("Mark as completed", h)

        # A part payment doesn't unlock work; full payment does
        record_payment(invoice=inv, amount=Decimal("1000"), method="mpesa", user=self.finance, transaction_reference="QWE1")
        job.refresh_from_db()
        self.assertEqual(job.status, "approved")
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            record_payment(invoice=inv, amount=Decimal("3640"), method="mpesa", user=self.finance, transaction_reference="QWE2")
        job.refresh_from_db()
        self.assertEqual(job.status, "paid")
        self.assertTrue(job.can_start_work)

        # Every receipt also goes to the company copy address
        copies = [m for m in mail.outbox if "accounts@getkelhonic.com" in m.to]
        self.assertEqual(len(copies), 1)
        self.assertIn("[Company copy]", copies[0].subject)
        self.assertIn(job.reference, copies[0].body)

        # Technician completes; office confirms; payout = 30% of pre-tax 4000
        services.complete_job(job, self.tech_user, "Breaker replaced and tested")
        payout = services.confirm_job(job, self.ops)
        self.assertEqual(payout.amount, Decimal("1200.00"))
        self.assertEqual(payout.status, "pending")
        services.mark_payout_paid(payout, self.finance, "M-Pesa", "PAYOUT1")
        payout.refresh_from_db()
        self.assertEqual(payout.status, "paid")

    def test_no_payout_unless_invoice_fully_paid(self):
        job = self.log_job()
        services.approve_job(job, self.ops, allow_work_before_payment=True)
        job.refresh_from_db()
        self.assertTrue(job.can_start_work)  # office override
        services.complete_job(job, self.tech_user, "Done")
        self.assertIsNone(services.confirm_job(job, self.ops))
        self.assertFalse(Payout.objects.exists())

    def test_technician_only_sees_own_jobs(self):
        job = self.log_job()
        self.client.force_login(self.other_tech)
        self.assertEqual(self.client.get(reverse("netdash:field_job", args=[job.public_id])).status_code, 403)

    def test_office_screens(self):
        job = self.log_job()
        self.client.force_login(self.ops)
        r = self.client.get(reverse("netdash:job", args=[job.public_id]))
        self.assertContains(r, "Approve and issue invoice")
        data = {"action": "approve", "tax_rate": "16", "discount": "0", "office_note": "OK",
                "lines-TOTAL_FORMS": "4", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "15",
                "lines-0-description": "Replace breaker", "lines-0-quantity": "1", "lines-0-unit": "pcs", "lines-0-unit_price": "3000"}
        self.client.post(reverse("netdash:job", args=[job.public_id]), data)
        job.refresh_from_db()
        self.assertEqual(job.status, "approved")
        self.assertEqual(job.invoice.subtotal, Decimal("3000.00"))  # office adjusted the price
        for name in ["pros", "jobs", "coverage", "integrity"]:
            self.assertEqual(self.client.get(reverse(f"netdash:{name}")).status_code, 200, name)

    def test_status_toggle(self):
        self.client.force_login(self.tech_user)
        self.client.post(reverse("netdash:field_status"), {"status": "busy"})
        self.pro.refresh_from_db()
        self.assertEqual(self.pro.live_status, "busy")


class Trust(Base):
    def paid_invoice(self):
        from apps.clients.models import Client
        from apps.invoices.models import InvoiceItem
        from apps.invoices.services import issue_invoice, recalculate
        c = Client.objects.create(name="Grace", email="g@example.com", phone="0711", country=self.ke)
        inv = Invoice.objects.create(client=c, country=self.ke, currency=self.ke.currency, due_date=timezone.localdate(), created_by=self.boss)
        InvoiceItem.objects.create(invoice=inv, description="Work", quantity=1, unit_price=Decimal("5000"))
        recalculate(inv)
        issue_invoice(inv, self.boss, send_email=False)
        return record_payment(invoice=inv, amount=inv.total, method="mpesa", user=self.finance, transaction_reference="ZZZ1")

    def test_receipt_check_genuine_and_fake(self):
        p = self.paid_invoice()
        r = self.client.get("/verify/", {"ref": p.reference.lower(), "amount": str(p.amount)})
        self.assertContains(r, "Genuine Kelhonic receipt")
        r = self.client.get("/verify/", {"ref": p.reference, "amount": "1.00"})
        self.assertContains(r, "match our records")
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.get("/verify/", {"ref": "KPP-PAY-FAKE"})
        self.assertContains(r, "find this receipt")
        self.assertEqual(ReceiptCheck.objects.count(), 3)
        self.assertEqual(ReceiptCheck.objects.filter(genuine=False).count(), 2)
        from apps.notifications.models import Notification
        self.assertTrue(Notification.objects.filter(recipient=self.finance, title__startswith="Warning: receipt").exists())

    def test_receipt_pdf_has_verification_qr(self):
        from apps.reports.pdf import receipt_pdf, verify_url
        p = self.paid_invoice()
        self.assertTrue(receipt_pdf(p).startswith(b"%PDF"))
        self.assertIn(f"/verify/?ref={p.reference}", verify_url(p))

    def test_payment_report_reaches_management(self):
        r = self.client.post("/report-payment/", {"reporter_name": "Joe", "reporter_phone": "0700", "technician_name": "Amos Lekuton",
                                                 "amount_requested": "3000", "details": "Asked me to send money to his own number", "website": ""})
        self.assertEqual(r.status_code, 302)
        rep = PaymentReport.objects.get()
        self.assertEqual(rep.professional, self.pro)
        row = next(x for x in services.integrity_report() if x["pro"] == self.pro)
        self.assertTrue(row["flag"])

    def test_many_contacts_few_jobs_is_flagged(self):
        for i in range(6):
            ContactEvent.objects.create(professional=self.pro, kind="call", visitor=f"v{i}")
        row = next(x for x in services.integrity_report() if x["pro"] == self.pro)
        self.assertTrue(row["flag"])
        self.assertEqual(row["ratio"], 0)

    def test_reviews_only_from_paid_completed_jobs(self):
        job = FieldJob.objects.create(professional=self.pro, service_type="electrical", customer_name="Grace", customer_phone="0711",
                                      town=self.maralal, location_detail="x", description="y")
        FieldJobItem.objects.create(job=job, description="Work", quantity=1, unit_price=Decimal("1000"))
        url = reverse("network:review", args=[services.review_token(job)])
        self.assertContains(self.client.get(url), "once it is paid and completed")
        inv = services.approve_job(job, self.ops, send_email=False)
        record_payment(invoice=inv, amount=inv.total, method="mpesa", user=self.finance, transaction_reference="RV1")
        job.refresh_from_db()
        services.complete_job(job, self.tech_user, "done")
        self.client.post(url, {"rating": "5", "reviewer_name": "Grace", "comment": "Quick and tidy"})
        self.assertEqual(Review.objects.count(), 1)
        self.client.post(url, {"rating": "1", "reviewer_name": "Grace", "comment": "again"})
        self.assertEqual(Review.objects.count(), 1)  # one review per job
        self.assertEqual(self.pro.rating(), (5.0, 1))
        self.assertIn("Quick and tidy", self.client.get(self.pro.get_absolute_url()).content.decode())
        self.assertEqual(self.client.get(reverse("network:review", args=["tampered"])).status_code, 404)


class WebApp(Base):
    def test_manifest_shortcuts(self):
        import json
        data = json.loads(self.client.get("/manifest.webmanifest").content)
        urls = [s["url"] for s in data["shortcuts"]]
        self.assertIn("/find/?trade=electrician&source=pwa", urls)
        self.assertIn("/find/?trade=plumber&source=pwa", urls)
        self.assertIn("/verify/", urls)

    def test_home_and_nav_entry_points(self):
        h = self.client.get("/").content.decode()
        self.assertIn('href="/find/?trade=electrician"', h)
        self.assertIn('href="/find/?trade=plumber"', h)
        self.assertIn('href="/find/"', h[h.index('<nav class="navbar'):h.index("</nav>")])
