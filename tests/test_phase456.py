"""
Phases 4–6: business workflows, client portal isolation, Paystack payments,
CMS, careers, reports/exports, PWA and security headers.
"""
import hashlib
import hmac
import json
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.clients.models import Client
from apps.core.models import CountryConfiguration, WebsiteSetting
from apps.employees.models import Department, Employee
from apps.enquiries.models import Enquiry
from apps.finance.models import Expense, Payment, PaystackTransaction
from apps.invoices.models import Invoice, InvoiceItem
from apps.invoices.services import recalculate as recalc_invoice
from apps.portal.models import SupportTicket
from apps.projects.models import Project, ProjectAssignment
from apps.quotations.models import Quotation, QuotationItem
from apps.quotations.services import recalculate as recalc_quote
from apps.services.models import ServiceCategory
from apps.website.models import Testimonial

PW = "Str0ng-Test-Passw0rd!"
TMP = tempfile.mkdtemp()
SECRET = "sk_test_unit_only_not_real"


def user(username, role=None, **kw):
    return CustomUser.objects.create_user(username, f"{username}@example.com", PW, first_name=username.title(),
                                          last_name="T", role=Role.objects.get(code=role) if role else None, **kw)


@override_settings(PRIVATE_MEDIA_ROOT=TMP, MEDIA_ROOT=TMP, PAYSTACK_SECRET_KEY=SECRET, PAYSTACK_PUBLIC_KEY="pk_test_x",
                   SITE_URL="https://example.test")
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        cls.ke = CountryConfiguration.objects.get(code="KE")
        cls.ke.default_tax_rate = Decimal("16")
        cls.ke.save()
        cls.ng = CountryConfiguration.objects.get(code="NG")
        cls.cat = ServiceCategory.objects.get(line="electrical")
        cls.admin = user("boss", Role.SUPER_ADMIN)
        cls.sales = user("seller", Role.SALES)
        cls.md = user("director", Role.MANAGING_DIRECTOR)
        cls.ops = user("opsman", Role.OPERATIONS_MANAGER)
        cls.finance = user("counter", Role.FINANCE)
        cls.hr = user("people", Role.HR)
        cls.tech = user("sparky", Role.ELECTRICAL)
        cls.tech2 = user("sparky2", Role.ELECTRICAL)
        cls.dept = Department.objects.get(code="electrical")
        cls.emp = Employee.objects.create(full_name="Sparky Tech", phone="1", department=cls.dept, position="Electrician",
                                          country=cls.ke, work_location="Nairobi", employment_date=timezone.localdate(),
                                          user=cls.tech, emergency_contact_name="Secret Contact")

    def setUp(self):
        cache.clear()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def login(self, u):
        self.client.force_login(u)

    def make_client(self, email="acme@example.com", **kw):
        return Client.objects.create(name=kw.pop("name", "Acme Ltd"), email=email, phone="0700", country=self.ke, **kw)

    def make_quote(self, client, status=Quotation.Status.DRAFT):
        today = timezone.localdate()
        q = Quotation.objects.create(client=client, service_category=self.cat, project_title="Rewire", project_location="Nairobi",
                                     country=self.ke, currency=self.ke.currency, issue_date=today, expiry_date=today + timedelta(days=30),
                                     tax_rate=Decimal("16"), prepared_by=self.sales, status=status)
        QuotationItem.objects.create(quotation=q, description="Cable", quantity=Decimal("10"), unit="m", unit_price=Decimal("100"))
        recalc_quote(q)
        return q

    def make_invoice(self, client, status=Invoice.Status.ISSUED, total=Decimal("1000")):
        today = timezone.localdate()
        inv = Invoice.objects.create(client=client, country=self.ke, currency=self.ke.currency, issue_date=today,
                                     due_date=today + timedelta(days=14), status=status)
        InvoiceItem.objects.create(invoice=inv, description="Works", quantity=Decimal("1"), unit_price=total)
        recalc_invoice(inv)
        inv.refresh_from_db()
        return inv


# ===================================================================== Phase 4
class EnquiryWorkflowTests(Base):
    def setUp(self):
        super().setUp()
        self.e = Enquiry.objects.create(full_name="Jane Doe", email="jane@example.com", phone="0700", country="KE",
                                        county_state="Nairobi", city="Nairobi", project_location="Westlands",
                                        project_type="commercial", service=self.cat, description="Office rewiring needed.")

    def test_assign_note_and_status(self):
        self.login(self.sales)
        url = reverse("dashboard:enquiries_detail", args=[self.e.public_id])
        self.client.post(url, {"wf-status": "contacted", "wf-assigned_to": self.ops.pk, "wf-follow_up_date": "", "save_workflow": "1"})
        self.client.post(url, {"note-body": "Called the client.", "add_note": "1"})
        self.e.refresh_from_db()
        self.assertEqual(self.e.status, "contacted")
        self.assertEqual(self.e.assigned_to, self.ops)
        self.assertEqual(self.e.notes.get().body, "Called the client.")
        self.assertTrue(self.ops.notifications.filter(title__contains=self.e.reference).exists())

    def test_convert_to_client_dedupes(self):
        existing = self.make_client(email="JANE@example.com")
        self.login(self.sales)
        r = self.client.post(reverse("dashboard:enquiries_to_client", args=[self.e.public_id]))
        self.assertRedirects(r, reverse("dashboard:clients_detail", args=[existing.public_id]))
        self.assertEqual(Client.objects.count(), 1)

    def test_convert_to_project(self):
        self.login(self.ops)
        r = self.client.post(reverse("dashboard:enquiries_to_project", args=[self.e.public_id]))
        project = Project.objects.get(enquiry=self.e)
        self.assertRedirects(r, reverse("dashboard:projects_detail", args=[project.public_id]))
        self.e.refresh_from_db()
        self.assertEqual(self.e.status, "won")
        self.assertEqual(project.client.email, "jane@example.com")

    def test_finance_cannot_manage_enquiries(self):
        self.login(self.finance)
        self.assertEqual(self.client.get(reverse("dashboard:enquiries")).status_code, 403)

    def test_attachment_download_requires_permission(self):
        self.e.attachment = SimpleUploadedFile("plan.pdf", b"%PDF-1.4 x", content_type="application/pdf")
        self.e.attachment_original_name = "plan.pdf"
        self.e.save()
        self.login(self.sales)
        r = self.client.get(reverse("dashboard:enquiries_attachment", args=[self.e.public_id]))
        self.assertEqual(r.status_code, 200)
        self.assertIn("attachment", r["Content-Disposition"])
        self.login(self.tech)
        self.assertEqual(self.client.get(reverse("dashboard:enquiries_attachment", args=[self.e.public_id])).status_code, 403)

    def test_csv_export_neutralises_formulas(self):
        Enquiry.objects.filter(pk=self.e.pk).update(full_name="=HYPERLINK(evil)")
        self.login(self.sales)
        body = self.client.get(reverse("dashboard:enquiries_export")).content.decode()
        self.assertIn("'=HYPERLINK(evil)", body)


class QuotationInvoiceFlowTests(Base):
    def post_quote(self, **extra):
        today = timezone.localdate()
        data = {
            "client": self.make_client().pk, "service_category": self.cat.pk, "project_title": "Office rewire",
            "project_location": "Nairobi", "country": self.ke.pk, "currency": self.ke.currency.pk,
            "issue_date": today.isoformat(), "expiry_date": (today + timedelta(days=30)).isoformat(),
            "tax_rate": "16", "discount": "100", "service_description": "", "payment_terms": "", "terms_and_conditions": "",
            "items-TOTAL_FORMS": "2", "items-INITIAL_FORMS": "0", "items-MIN_NUM_FORMS": "1", "items-MAX_NUM_FORMS": "1000",
            "items-0-description": "Cable", "items-0-quantity": "10", "items-0-unit": "m", "items-0-unit_price": "150",
            "items-1-description": "Labour", "items-1-quantity": "2", "items-1-unit": "day", "items-1-unit_price": "2500",
        }
        data.update(extra)
        return self.client.post(reverse("dashboard:quotations_create"), data)

    def test_create_quotation_with_line_items(self):
        self.login(self.sales)
        r = self.post_quote()
        q = Quotation.objects.get()
        self.assertRedirects(r, reverse("dashboard:quotations_detail", args=[q.public_id]))
        self.assertEqual(q.subtotal, Decimal("6500.00"))
        self.assertEqual(q.tax_amount, Decimal("1024.00"))  # (6500 - 100) * 16%
        self.assertEqual(q.grand_total, Decimal("7424.00"))
        self.assertEqual(q.prepared_by, self.sales)

    def test_currency_country_mismatch_rejected(self):
        self.login(self.sales)
        self.post_quote(currency=self.ng.currency.pk)
        self.assertEqual(Quotation.objects.count(), 0)

    def test_full_workflow_with_permissions_and_email(self):
        q = self.make_quote(self.make_client())
        self.login(self.sales)
        act = lambda a: self.client.post(reverse("dashboard:quotations_action", args=[q.public_id, a]))  # noqa: E731
        act("submit")
        self.assertEqual(act("approve").status_code, 403)  # sales cannot approve
        self.login(self.md)
        with self.captureOnCommitCallbacks(execute=True):
            act("approve")
        q.refresh_from_db()
        self.assertEqual(q.status, "approved")
        self.login(self.sales)
        mail.outbox.clear()
        act("send")
        q.refresh_from_db()
        self.assertEqual(q.status, "sent")
        sent = [m for m in mail.outbox if q.number in m.subject]
        self.assertTrue(sent and sent[0].attachments[0][0].endswith(".pdf"))
        self.assertTrue(sent[0].attachments[0][1].startswith(b"%PDF"))

    def test_edit_locked_after_submission(self):
        q = self.make_quote(self.make_client(), status=Quotation.Status.APPROVED)
        self.login(self.sales)
        self.assertRedirects(self.client.get(reverse("dashboard:quotations_edit", args=[q.public_id])),
                             reverse("dashboard:quotations_detail", args=[q.public_id]))

    def test_accepted_quote_to_project_and_invoice(self):
        q = self.make_quote(self.make_client(), status=Quotation.Status.ACCEPTED)
        self.login(self.admin)
        self.client.post(reverse("dashboard:quotations_to_project", args=[q.public_id]))
        p = Project.objects.get(quotation=q)
        self.assertEqual(p.contract_value, q.grand_total)
        self.client.post(reverse("dashboard:quotations_to_invoice", args=[q.public_id]))
        inv = Invoice.objects.get(quotation=q)
        self.assertEqual(inv.total, q.grand_total)
        self.assertEqual(inv.project, p)
        self.assertEqual(inv.status, "draft")

    def test_issue_invoice_emails_pdf_and_pay_link(self):
        inv = self.make_invoice(self.make_client(), status=Invoice.Status.DRAFT)
        self.login(self.finance)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("dashboard:invoices_action", args=[inv.public_id, "issue"]))
        inv.refresh_from_db()
        self.assertEqual(inv.status, "issued")
        m = [m for m in mail.outbox if inv.number in m.subject][0]
        self.assertIn("https://example.test/portal/pay/", m.alternatives[0][0])
        self.assertTrue(m.attachments[0][1].startswith(b"%PDF"))

    def test_record_payment_view_and_receipt(self):
        inv = self.make_invoice(self.make_client(), total=Decimal("1000"))
        self.login(self.finance)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("dashboard:payments_record", args=[inv.public_id]), {
                "amount": "400", "payment_date": timezone.localdate().isoformat(), "method": "mpesa",
                "transaction_reference": "QAZ123", "notes": ""})
        inv.refresh_from_db()
        self.assertEqual(inv.status, "partially_paid")
        p = Payment.objects.get()
        self.assertEqual(self.client.get(reverse("dashboard:payments_receipt", args=[p.public_id]))["Content-Type"], "application/pdf")
        self.assertTrue(any(m.subject.startswith("Receipt ") for m in mail.outbox))

    def test_sales_cannot_record_payments(self):
        inv = self.make_invoice(self.make_client())
        self.login(self.sales)
        r = self.client.post(reverse("dashboard:payments_record", args=[inv.public_id]),
                             {"amount": "1", "payment_date": timezone.localdate().isoformat(), "method": "cash"})
        self.assertEqual(r.status_code, 403)


class ExpenseTests(Base):
    def test_record_and_approve_with_segregation(self):
        self.login(self.finance)
        self.client.post(reverse("dashboard:expenses_create"), {
            "category": "materials", "project": "", "description": "Cable drums", "supplier": "Supplier",
            "amount": "5000", "country": self.ke.pk, "currency": self.ke.currency.pk,
            "expense_date": timezone.localdate().isoformat(), "payment_method": "cash"})
        e = Expense.objects.get()
        self.client.post(reverse("dashboard:expenses_decide", args=[e.public_id, "approve"]))
        e.refresh_from_db()
        self.assertEqual(e.approval_status, "pending")  # cannot approve own expense
        self.login(self.md)
        self.client.post(reverse("dashboard:expenses_decide", args=[e.public_id, "approve"]))
        e.refresh_from_db()
        self.assertEqual(e.approval_status, "approved")
        self.assertEqual(e.approved_by, self.md)


class ProjectAccessTests(Base):
    def setUp(self):
        super().setUp()
        self.p = Project.objects.create(title="Mall wiring", category=self.cat, country=self.ke, location="Nairobi",
                                        description="d", client=self.make_client())
        ProjectAssignment.objects.create(project=self.p, employee=self.emp)
        self.other = Project.objects.create(title="Other", category=self.cat, country=self.ke, location="X", description="d")

    def test_technician_sees_only_assigned(self):
        self.login(self.tech)
        r = self.client.get(reverse("dashboard:projects"))
        self.assertContains(r, "Mall wiring")
        self.assertNotContains(r, ">Other<")
        self.assertEqual(self.client.get(reverse("dashboard:projects_detail", args=[self.other.public_id])).status_code, 404)

    def test_technician_posts_update_but_cannot_change_status(self):
        self.login(self.tech)
        self.client.post(reverse("dashboard:projects_action", args=[self.p.public_id, "update"]),
                         {"up-kind": "work_report", "up-body": "Conduits installed.", "up-progress": "40"})
        self.p.refresh_from_db()
        self.assertEqual(self.p.progress, 40)
        self.assertFalse(self.p.updates.get(kind="work_report").client_visible)  # technicians can't publish to client
        r = self.client.post(reverse("dashboard:projects_action", args=[self.p.public_id, "status"]), {"status": "completed"})
        self.assertEqual(r.status_code, 403)

    def test_unassigned_technician_blocked(self):
        self.login(self.tech2)
        self.assertEqual(self.client.get(reverse("dashboard:projects_detail", args=[self.p.public_id])).status_code, 404)

    def test_status_change_notifies_client(self):
        self.login(self.ops)
        with self.captureOnCommitCallbacks(execute=True):
            self.client.post(reverse("dashboard:projects_action", args=[self.p.public_id, "status"]), {"status": "completed"})
        self.p.refresh_from_db()
        self.assertEqual((self.p.status, self.p.progress), ("completed", 100))
        self.assertIsNotNone(self.p.completion_date)
        self.assertTrue(any(self.p.reference in m.subject for m in mail.outbox))

    def test_assignment_notifies_employee(self):
        self.login(self.ops)
        self.client.post(reverse("dashboard:projects_action", args=[self.other.public_id, "assign"]),
                         {"employee": self.emp.pk, "role_on_project": "Lead"})
        self.assertTrue(self.tech.notifications.filter(title__contains=self.other.reference).exists())

    def test_ops_cannot_see_employee_sensitive_data(self):
        self.login(self.ops)
        r = self.client.get(reverse("dashboard:employees_detail", args=[self.emp.public_id]))
        self.assertNotContains(r, "Secret Contact")
        self.login(self.hr)
        self.assertContains(self.client.get(reverse("dashboard:employees_detail", args=[self.emp.public_id])), "Secret Contact")


# ===================================================================== Phase 5
class CMSAndCareersTests(Base):
    def test_homepage_content_editable_without_code(self):
        self.login(self.admin)
        site = WebsiteSetting.load()
        data = {f: getattr(site, f) for f in ["intro_heading", "intro_text", "cta_heading", "cta_text", "hero_subheading"]}
        data["hero_heading"] = "Power you can trust"
        r = self.client.post(reverse("dashboard:content_site", args=["homepage"]), data)
        self.assertRedirects(r, reverse("dashboard:content"))
        self.assertContains(self.client.get("/"), "Power you can trust")

    def test_testimonial_requires_client_approval(self):
        self.login(self.admin)
        self.client.post(reverse("dashboard:content_collection_new", args=["testimonials"]),
                         {"client_name": "X", "quote": "Great", "is_published": "on", "order": 0})
        self.assertFalse(Testimonial.objects.exists())

    def test_contact_details_shown_publicly(self):
        r = self.client.get("/contact/")
        for text in ["+254 768 294 026", "info@getkelhonic.com", "support@getkelhonic.com"]:
            self.assertContains(r, text)

    def test_hr_manages_vacancies_sales_cannot(self):
        self.login(self.sales)
        self.assertEqual(self.client.get(reverse("dashboard:careers")).status_code, 403)
        self.login(self.hr)
        self.client.post(reverse("dashboard:careers_create"), {
            "title": "Plumber", "department": "Plumbing", "employment_type": "full_time", "country": self.ke.pk,
            "work_location": "Nairobi", "summary": "S", "description": "D", "is_published": "on"})
        self.assertContains(self.client.get("/careers/"), "Plumber")


class PortalTests(Base):
    def setUp(self):
        super().setUp()
        self.c1 = self.make_client(email="one@example.com", name="Client One")
        self.c2 = self.make_client(email="two@example.com", name="Client Two")
        self.u1 = CustomUser.objects.create_user("c1", "one@example.com", PW, user_type=CustomUser.UserType.CLIENT)
        self.c1.portal_user = self.u1
        self.c1.save()

    def test_register_then_activate_links_existing_client(self):
        r = self.client.post(reverse("portal:register"), {
            "full_name": "Client Two", "email": "two@example.com", "phone": "0700", "organisation": "",
            "country": self.ke.pk, "password1": "Another-Str0ng-Pass", "password2": "Another-Str0ng-Pass", "consent": "on", "age_confirmed": "on", "website": ""})
        self.assertEqual(r.status_code, 200)
        u = CustomUser.objects.get(email="two@example.com")
        self.assertFalse(u.is_active)  # nothing visible until the email is verified
        link = [l for l in mail.outbox[-1].alternatives[0][0].split('"') if "/portal/activate/" in l][0].replace("https://example.test", "")
        self.client.get(link.replace("&amp;", "&"))
        u.refresh_from_db()
        self.c2.refresh_from_db()
        self.assertTrue(u.is_active)
        self.assertEqual(self.c2.portal_user, u)

    def test_staff_cannot_use_portal_and_clients_cannot_use_dashboard(self):
        r = self.client.post(reverse("portal:login"), {"username": "seller@example.com", "password": PW})
        self.assertNotIn("_auth_user_id", self.client.session)
        self.client.force_login(self.u1)
        self.assertEqual(self.client.get(reverse("dashboard:overview")).status_code, 403)
        _ = r

    def test_client_data_isolation_by_url(self):
        q2 = self.make_quote(self.c2, status=Quotation.Status.SENT)
        inv2 = self.make_invoice(self.c2)
        p2 = Project.objects.create(title="Secret", category=self.cat, country=self.ke, location="X", description="d", client=self.c2)
        self.client.force_login(self.u1)
        for url in [reverse("portal:quotation_detail", args=[q2.public_id]), reverse("portal:quotation_pdf", args=[q2.public_id]),
                    reverse("portal:invoice_detail", args=[inv2.public_id]), reverse("portal:invoice_pdf", args=[inv2.public_id]),
                    reverse("portal:project_detail", args=[p2.public_id])]:
            self.assertEqual(self.client.get(url).status_code, 404, url)
        self.assertEqual(self.client.post(reverse("portal:quotation_respond", args=[q2.public_id]), {"decision": "accept"}).status_code, 404)

    def test_drafts_and_internal_notes_hidden(self):
        draft_q = self.make_quote(self.c1)
        draft_inv = self.make_invoice(self.c1, status=Invoice.Status.DRAFT)
        p = Project.objects.create(title="Mine", category=self.cat, country=self.ke, location="X", description="d",
                                   client=self.c1, internal_notes="INTERNAL-ONLY", budget=Decimal("999"))
        p.updates.create(kind="technical_note", body="TECH-NOTE-HIDDEN")
        self.client.force_login(self.u1)
        self.assertEqual(self.client.get(reverse("portal:quotation_detail", args=[draft_q.public_id])).status_code, 404)
        self.assertEqual(self.client.get(reverse("portal:invoice_detail", args=[draft_inv.public_id])).status_code, 404)
        r = self.client.get(reverse("portal:project_detail", args=[p.public_id]))
        self.assertNotContains(r, "INTERNAL-ONLY")
        self.assertNotContains(r, "TECH-NOTE-HIDDEN")

    def test_client_accepts_quotation(self):
        q = self.make_quote(self.c1, status=Quotation.Status.SENT)
        self.client.force_login(self.u1)
        # Accepting now means signing: the old one-click accept only points the client to the signature form.
        self.client.post(reverse("portal:quotation_respond", args=[q.public_id]), {"decision": "accept"})
        q.refresh_from_db()
        self.assertEqual(q.status, "sent")
        self.client.post(reverse("portal:quotation_sign", args=[q.public_id]),
                         {"signer_name": "Jane Wanjiru", "signer_title": "Bursar", "signature": "", "agree": "on"})
        q.refresh_from_db()
        self.assertEqual(q.status, "accepted")
        self.assertEqual(q.signatures.get().signer_name, "Jane Wanjiru")

    def test_profile_cannot_change_email(self):
        self.client.force_login(self.u1)
        self.client.post(reverse("portal:profile"), {"phone": "0711", "physical_address": "Rd", "city": "Nbi",
                                                     "county_state": "Nbi", "email": "hijack@example.com"})
        self.c1.refresh_from_db()
        self.assertEqual((self.c1.phone, self.c1.email), ("0711", "one@example.com"))

    def test_support_request(self):
        self.client.force_login(self.u1)
        self.client.post(reverse("portal:support"), {"category": "general", "project": "", "subject": "Help", "message": "Question"})
        t = SupportTicket.objects.get()
        self.assertEqual(t.client, self.c1)
        self.assertEqual(t.messages.count(), 1)


# ===================================================================== Paystack
class PaystackTests(Base):
    def setUp(self):
        super().setUp()
        self.c1 = self.make_client(email="payer@example.com")
        self.u1 = CustomUser.objects.create_user("payer", "payer@example.com", PW, user_type=CustomUser.UserType.CLIENT)
        self.c1.portal_user = self.u1
        self.c1.save()
        self.inv = self.make_invoice(self.c1, total=Decimal("1000"))  # 1160.00 incl. no tax (tax 0 on invoice)

    RECEIPT = {"receipt_name": "Jane Wanjiru", "receipt_email": "jane@example.com", "receipt_phone": "+254 700 111 222",
               "receipt_organisation": "Wanjiru Holdings", "receipt_tax_pin": "A012345678Z", "confirm_receipt": "on"}

    def start(self, data=None):
        self.client.force_login(self.u1)
        with mock.patch("apps.finance.paystack._api", return_value={"authorization_url": "https://checkout.paystack.com/abc",
                                                                      "reference": "x"}) as api:
            r = self.client.post(reverse("portal:invoice_pay", args=[self.inv.public_id]),
                                 self.RECEIPT if data is None else data)
        return r, api

    def pay(self):
        self.start()
        ref = PaystackTransaction.objects.get().reference
        with mock.patch("apps.finance.paystack._api", return_value=self.verified(ref)), self.captureOnCommitCallbacks(execute=True):
            r = self.client.get(reverse("portal:paystack_callback") + f"?reference={ref}")
        return r, Payment.objects.get()

    def test_receipt_confirmation_is_required(self):
        data = dict(self.RECEIPT)
        data.pop("confirm_receipt")
        r, api = self.start(data)
        self.assertEqual(r.status_code, 200)
        api.assert_not_called()
        self.assertContains(r, "data-show-modal")
        self.assertFalse(PaystackTransaction.objects.exists())

    def test_receipt_details_required(self):
        r, api = self.start({"confirm_receipt": "on"})
        self.assertEqual(r.status_code, 200)
        api.assert_not_called()

    def test_detail_page_has_receipt_dialog(self):
        self.client.force_login(self.u1)
        r = self.client.get(reverse("portal:invoice_detail", args=[self.inv.public_id]))
        self.assertContains(r, 'id="receiptModal"')
        self.assertContains(r, "Produce a detailed receipt")

    def test_receipt_details_stored_and_sent_to_paystack(self):
        r, api = self.start()
        txn = PaystackTransaction.objects.get()
        self.assertEqual((txn.email, txn.receipt_name, txn.receipt_tax_pin), ("jane@example.com", "Jane Wanjiru", "A012345678Z"))
        self.assertEqual(api.call_args.kwargs["json"]["email"], "jane@example.com")

    def test_callback_redirects_to_detailed_receipt(self):
        from apps.finance.services import receipt_link
        r, p = self.pay()
        self.assertEqual(r.status_code, 302)
        from django.core import signing
        self.assertTrue(r.url.startswith("/portal/receipt/"))
        token = r.url.rstrip("/").split("/")[-1]
        self.assertEqual(signing.loads(token, salt="receipt"), str(p.public_id))
        self.assertEqual((p.payer_name, p.payer_email, p.payer_organisation), ("Jane Wanjiru", "jane@example.com", "Wanjiru Holdings"))
        self.client.logout()
        page = self.client.get(r.url)
        for text in ["Jane Wanjiru", "Wanjiru Holdings", "A012345678Z", "+254 700 111 222", "PAID", self.inv.number,
                     "Kenya Shillings one thousand only", "Balance remaining"]:
            self.assertContains(page, text)
        pdf = self.client.get(r.url + "pdf/")
        self.assertEqual(pdf["Content-Type"], "application/pdf")
        self.assertTrue(pdf.content.startswith(b"%PDF"))

    def test_receipt_emailed_to_payer_with_pdf(self):
        r, p = self.pay()
        m = [m for m in mail.outbox if m.subject.startswith("Receipt ")][0]
        self.assertIn("jane@example.com", m.to)
        self.assertTrue(any(a[0].endswith(".pdf") for a in m.attachments))

    def test_tampered_receipt_link_rejected(self):
        self.assertEqual(self.client.get(reverse("portal:receipt", args=["bad:token"])).status_code, 400)
        self.assertEqual(self.client.get(reverse("portal:receipt_pdf", args=["bad:token"])).status_code, 400)

    def test_amount_in_words(self):
        from apps.core.money import amount_in_words
        self.assertEqual(amount_in_words(Decimal("1250.50"), "KES"),
                         "Kenya Shillings one thousand, two hundred and fifty, and fifty cents only")

    def test_initialize_uses_server_side_amount(self):
        r, api = self.start()
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r.url, "https://checkout.paystack.com/abc")
        payload = api.call_args.kwargs["json"]
        self.assertEqual(payload["amount"], 100000)  # 1000.00 KES in cents
        self.assertEqual(payload["currency"], "KES")
        self.assertEqual(PaystackTransaction.objects.get().amount, Decimal("1000.00"))

    def verified(self, ref, amount=100000, currency="KES", status="success"):
        return {"reference": ref, "status": status, "amount": amount, "currency": currency, "channel": "card",
                "gateway_response": "Approved", "paid_at": "2026-11-21T10:00:00Z", "id": 1}

    def test_callback_verifies_and_records_once(self):
        self.start()
        ref = PaystackTransaction.objects.get().reference
        with mock.patch("apps.finance.paystack._api", return_value=self.verified(ref)), self.captureOnCommitCallbacks(execute=True):
            self.client.get(reverse("portal:paystack_callback") + f"?reference={ref}")
            self.client.get(reverse("portal:paystack_callback") + f"?reference={ref}")  # duplicate callback
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.status, "paid")
        self.assertEqual(Payment.objects.count(), 1)
        p = Payment.objects.get()
        self.assertEqual((p.method, p.channel, p.recorded_by), ("paystack", "gateway", None))
        self.assertTrue(any(m.subject.startswith("Receipt ") for m in mail.outbox))

    def test_tampered_amount_not_recorded(self):
        self.start()
        ref = PaystackTransaction.objects.get().reference
        with mock.patch("apps.finance.paystack._api", return_value=self.verified(ref, amount=100)):
            self.client.get(reverse("portal:paystack_callback") + f"?reference={ref}")
        self.assertEqual(Payment.objects.count(), 0)
        self.assertEqual(PaystackTransaction.objects.get().status, "mismatch")

    def test_failed_payment_not_recorded(self):
        self.start()
        ref = PaystackTransaction.objects.get().reference
        with mock.patch("apps.finance.paystack._api", return_value=self.verified(ref, status="failed")):
            self.client.get(reverse("portal:paystack_callback") + f"?reference={ref}")
        self.assertEqual(Payment.objects.count(), 0)

    def test_webhook_rejects_bad_signature(self):
        body = json.dumps({"event": "charge.success", "data": {"reference": "x"}}).encode()
        r = self.client.post(reverse("portal:paystack_webhook"), body, content_type="application/json",
                             HTTP_X_PAYSTACK_SIGNATURE="forged")
        self.assertEqual(r.status_code, 400)

    def test_webhook_with_valid_signature_records_payment(self):
        self.start()
        ref = PaystackTransaction.objects.get().reference
        body = json.dumps({"event": "charge.success", "data": self.verified(ref)}).encode()
        sig = hmac.new(SECRET.encode(), body, hashlib.sha512).hexdigest()
        with mock.patch("apps.finance.paystack._api", return_value=self.verified(ref)):
            r = self.client.post(reverse("portal:paystack_webhook"), body, content_type="application/json",
                                 HTTP_X_PAYSTACK_SIGNATURE=sig)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(Payment.objects.count(), 1)

    def test_signed_pay_link_and_tampering(self):
        from apps.invoices.services import pay_link
        self.client.logout()
        self.assertContains(self.client.get(pay_link(self.inv)), "Pay securely with Paystack")
        self.assertEqual(self.client.get(reverse("portal:invoice_pay_link", args=["tampered:token"])).status_code, 400)

    @override_settings(PAYSTACK_SECRET_KEY="", PAYSTACK_PUBLIC_KEY="")
    def test_no_pay_button_without_keys(self):
        self.client.force_login(self.u1)
        self.assertNotContains(self.client.get(reverse("portal:invoice_detail", args=[self.inv.public_id])), "Pay KSh")


# ===================================================================== Phase 6 & platform
class ReportsTests(Base):
    def test_every_report_and_export(self):
        inv = self.make_invoice(self.make_client())
        _ = inv
        self.login(self.admin)
        from apps.reports.definitions import REPORTS
        for key in REPORTS:
            self.assertEqual(self.client.get(reverse("dashboard:reports_view", args=[key])).status_code, 200, key)
        self.assertEqual(self.client.get(reverse("dashboard:reports_view", args=["invoices"]) + "?format=csv")["Content-Type"], "text/csv; charset=utf-8")
        x = self.client.get(reverse("dashboard:reports_view", args=["payments"]) + "?format=xlsx")
        self.assertTrue(x.content.startswith(b"PK"))
        self.assertTrue(self.client.get(reverse("dashboard:reports_view", args=["projects"]) + "?format=pdf").content.startswith(b"%PDF"))
        self.assertTrue(self.client.get(reverse("dashboard:reports_financial")).content.startswith(b"%PDF"))

    def test_report_permissions(self):
        self.login(self.sales)
        self.assertEqual(self.client.get(reverse("dashboard:reports_view", args=["payments"])).status_code, 403)
        self.assertEqual(self.client.get(reverse("dashboard:reports_view", args=["enquiries"])).status_code, 200)


class PlatformTests(Base):
    def test_security_headers(self):
        r = self.client.get("/")
        csp = r["Content-Security-Policy"]
        self.assertIn("script-src 'self' 'nonce-", csp)
        self.assertIn("frame-ancestors 'none'", csp)
        self.assertIn("Permissions-Policy", r.headers)

    def test_inline_scripts_carry_nonce(self):
        r = self.client.get("/")
        nonce = r["Content-Security-Policy"].split("'nonce-")[1].split("'")[0]
        self.assertIn(f'nonce="{nonce}"', r.content.decode())

    def test_pwa_endpoints(self):
        m = self.client.get("/manifest.webmanifest")
        self.assertEqual(json.loads(m.content)["display"], "standalone")
        sw = self.client.get("/sw.js")
        self.assertEqual(sw["Content-Type"], "application/javascript")
        self.assertIn("push", sw.content.decode())
        self.assertEqual(self.client.get("/offline/").status_code, 200)

    def test_cookie_policy_and_notice(self):
        self.assertContains(self.client.get("/cookies/"), "csrftoken")
        self.assertContains(self.client.get("/"), "kpCookie")

    def test_scheduled_notifications(self):
        p = Project.objects.create(title="Due", category=self.cat, country=self.ke, location="X", description="d",
                                   project_manager=self.ops, expected_completion_date=timezone.localdate() + timedelta(days=2))
        call_command("send_scheduled_notifications", verbosity=0)
        self.assertTrue(self.ops.notifications.filter(title__contains=p.reference).exists())

    def test_push_subscription_requires_config(self):
        self.login(self.sales)
        r = self.client.post("/push/subscribe/", json.dumps({"endpoint": "https://x", "keys": {}}), content_type="application/json")
        self.assertEqual(r.status_code, 400)


class PayInvoicePageTests(Base):
    def setUp(self):
        super().setUp()
        self.c = self.make_client(email="payer2@example.com")
        self.inv = self.make_invoice(self.c)

    def test_matching_number_and_email_redirects_to_payment(self):
        r = self.client.post(reverse("pay_invoice"), {"invoice_number": self.inv.number.lower(), "email": "PAYER2@example.com", "website": ""})
        self.assertEqual(r.status_code, 302)
        self.assertIn("/portal/pay/", r.url)
        self.assertContains(self.client.get(r.url), "Pay securely with Paystack")

    def test_wrong_email_gives_generic_error(self):
        r = self.client.post(reverse("pay_invoice"), {"invoice_number": self.inv.number, "email": "other@example.com", "website": ""})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "couldn&#x27;t find an open invoice")

    def test_draft_invoice_not_payable(self):
        draft = self.make_invoice(self.c, status=Invoice.Status.DRAFT)
        r = self.client.post(reverse("pay_invoice"), {"invoice_number": draft.number, "email": self.c.email, "website": ""})
        self.assertEqual(r.status_code, 200)

    @override_settings(FORM_RATE_LIMITS={"pay_lookup": (2, 3600)})
    def test_rate_limited(self):
        for _ in range(3):
            r = self.client.post(reverse("pay_invoice"), {"invoice_number": "X", "email": "x@example.com", "website": ""})
        self.assertContains(r, "Too many attempts")

    def test_new_contact_details_published(self):
        r = self.client.get("/contact/")
        for text in ["+254 704 639 942", "+234 805 793 4964", "wa.me/254768294036"]:
            self.assertContains(r, text)
        self.assertContains(self.client.get("/"), "Pay an invoice")
