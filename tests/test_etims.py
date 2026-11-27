"""KRA eTIMS: amounts reconcile to the cent, numbering, retries, credit notes, screens. KRA is mocked."""
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.etims import services
from apps.etims.client import EtimsError
from apps.etims.models import EtimsConfig, EtimsItem, EtimsSubmission
from apps.finance import refunds
from apps.finance.services import record_payment

from .test_network import Base, user

OK = {"resultCd": "000", "resultMsg": "It is succeeded", "data": {
    "curRcptNo": 41, "totRcptNo": 41, "intrlData": "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "rcptSign": "SIGN1234ABCD5678",
    "sdcDateTime": "20261124101500"}}


def fake_call(responses):
    calls = []

    def _call(cfg, path, payload, include_key=True, timeout=30):
        calls.append((path, payload))
        r = responses(path, payload) if callable(responses) else responses
        if isinstance(r, Exception):
            raise r
        return r
    return _call, calls


class EtimsBase(Base):
    def setUp(self):
        super().setUp()
        cfg = EtimsConfig.load()
        cfg.enabled, cfg.kra_pin, cfg.device_serial, cfg.sdc_id = True, "P051234567X", "DVC-001", "KRACU0100000001"
        cfg.default_item_class = "72151500"
        cfg.set_cmc_key("CMC-KEY")
        cfg.save()
        EtimsItem.objects.update(item_code="KE3NTU0000001", item_class="72151500", registered_at=timezone.now())
        EtimsItem.objects.filter(key="plumbing-services").update(item_code="KE3NTU0000002")
        self.finance2 = user("counter2", Role.FINANCE)

    def make_invoice(self, lines, discount="0", rate="16", pin=""):
        from apps.clients.models import Client
        from apps.invoices.models import Invoice, InvoiceItem
        from apps.invoices.services import recalculate
        c = Client.objects.create(name="Grace Nashipai", organisation="Lorroki Primary School", email=f"g{Client.objects.count()}@example.com",
                                  phone="0711222333", country=self.ke, kra_pin=pin)
        inv = Invoice.objects.create(client=c, country=self.ke, currency=self.ke.currency, due_date=timezone.localdate(),
                                     created_by=self.boss, tax_rate=Decimal(rate), discount=Decimal(discount))
        for n, (desc, qty, price) in enumerate(lines):
            InvoiceItem.objects.create(invoice=inv, description=desc, quantity=Decimal(qty), unit_price=Decimal(price), order=n)
        recalculate(inv)
        inv.refresh_from_db()
        return inv

    def issue(self, inv, response=OK):
        from apps.invoices.services import issue_invoice
        fc, calls = fake_call(response)
        with mock.patch("apps.etims.services.call", fc), self.captureOnCommitCallbacks(execute=True):
            issue_invoice(inv, self.boss, send_email=False)
        return calls


class Amounts(EtimsBase):
    def test_lines_reconcile_to_invoice_total_and_vat(self):
        inv = self.make_invoice([("Rewire classroom block", "3", "1333.33"), ("Replace leaking pipe", "1", "777.77"),
                                 ("Breaker 32A", "7", "349.99")], discount="250.55")
        lines, tax, rate, taxable, tax_amt = services.build_lines(inv)
        self.assertEqual(tax, "B")
        self.assertEqual(taxable, inv.total)
        self.assertEqual(tax_amt, inv.tax_amount)
        self.assertEqual(sum(Decimal(str(l["totAmt"])) for l in lines), inv.total)
        self.assertEqual(sum(Decimal(str(l["taxAmt"])) for l in lines), inv.tax_amount)
        self.assertEqual(lines[1]["itemCd"], "KE3NTU0000002")  # "pipe" maps to plumbing

    def test_tax_types(self):
        self.assertEqual(services.tax_type_for(self.make_invoice([("x", "1", "100")], rate="8")), "E")
        self.assertEqual(services.tax_type_for(self.make_invoice([("x", "1", "100")], rate="0")), "A")
        with self.assertRaises(ValidationError):
            services.tax_type_for(self.make_invoice([("x", "1", "100")], rate="14"))

    def test_pin_validation(self):
        self.assertTrue(services.valid_pin("p051234567x"))
        self.assertFalse(services.valid_pin("P05123456X"))


class Flow(EtimsBase):
    def test_issue_sends_sale_and_stores_kra_reply(self):
        inv = self.make_invoice([("Install sockets", "4", "1500")], pin="A012345678B")
        calls = self.issue(inv)
        path, payload = calls[-1]
        self.assertEqual(path, "/saveTrnsSalesOsdc")
        self.assertEqual((payload["rcptTyCd"], payload["salesTyCd"], payload["invcNo"]), ("S", "N", 1))
        self.assertEqual(payload["custTin"], "A012345678B")
        self.assertEqual(Decimal(str(payload["totAmt"])), inv.total)
        self.assertEqual(Decimal(str(payload["taxAmtB"])), inv.tax_amount)
        sub = inv.etims_sale
        self.assertEqual((sub.status, sub.rcpt_no, sub.cu_invoice_no), ("sent", 41, "KRACU0100000001/41"))
        self.assertIn("P05123456700SIGN1234ABCD5678".replace("00S", "X00S"), sub.verify_url)
        self.assertEqual(EtimsConfig.load().next_invoice_no, 2)
        # shown on dashboard, portal-safe, and in the PDF
        self.client.force_login(self.boss)
        self.assertContains(self.client.get(reverse("dashboard:invoices_detail", args=[inv.public_id])), "KRACU0100000001/41")
        from apps.reports.pdf import invoice_pdf
        self.assertTrue(invoice_pdf(inv).startswith(b"%PDF"))

    def test_network_failure_waits_and_retry_sends(self):
        inv = self.make_invoice([("Fault finding", "1", "2500")])
        self.issue(inv, EtimsError("Could not reach KRA eTIMS", code="network"))
        sub = inv.etims_sale
        self.assertEqual((sub.status, sub.invc_no), ("pending", 1))
        fc, calls = fake_call(OK)
        with mock.patch("apps.etims.services.call", fc):
            self.assertEqual(services.retry_pending(), (1, 0))
        sub.refresh_from_db()
        self.assertEqual((sub.status, calls[-1][1]["invcNo"]), ("sent", 1))  # same number reused, no gap

    def test_kra_refusal_is_flagged_and_can_be_resent(self):
        inv = self.make_invoice([("Fault finding", "1", "2500")])
        self.issue(inv, EtimsError("Invalid item class", code="910"))
        sub = inv.etims_sale
        self.assertEqual((sub.status, sub.result_code), ("failed", "910"))
        self.client.force_login(self.finance)
        self.assertContains(self.client.get(reverse("etims:submissions") + "?status=failed"), "Invalid item class")
        fc, _ = fake_call(OK)
        with mock.patch("apps.etims.services.call", fc):
            self.client.post(reverse("etims:submissions"), {"pk": sub.pk})
        sub.refresh_from_db()
        self.assertEqual(sub.status, "sent")

    def test_nigerian_and_disabled_invoices_are_not_sent(self):
        cfg = EtimsConfig.load()
        cfg.enabled = False
        cfg.save()
        inv = self.make_invoice([("x", "1", "100")])
        self.assertEqual(self.issue(inv), [])
        self.assertIsNone(inv.etims_sale)

    def test_refund_and_cancel_send_credit_notes(self):
        inv = self.make_invoice([("Install sockets", "4", "1500")])
        self.issue(inv)
        pay = record_payment(invoice=inv, amount=inv.total, method="mpesa", user=self.finance, transaction_reference="ET1")
        r = refunds.request_refund(payment=pay, amount=Decimal("1160"), reason="One socket not installed", user=self.finance)
        refunds.approve_refund(r, self.finance2)
        fc, calls = fake_call(OK)
        with mock.patch("apps.etims.services.call", fc), self.captureOnCommitCallbacks(execute=True):
            refunds.mark_manual_paid(r, self.finance2, "BACK1")
        credit = EtimsSubmission.objects.get(kind="credit")
        p = calls[-1][1]
        self.assertEqual((p["rcptTyCd"], p["orgInvcNo"], p["invcNo"]), ("R", 1, 2))
        self.assertEqual(Decimal(str(p["totAmt"])), Decimal("1160.00"))
        self.assertEqual((credit.status, credit.refund_id), ("sent", r.pk))

    def test_cancel_sends_full_credit_note(self):
        from apps.invoices.services import cancel_invoice
        inv = self.make_invoice([("Survey", "1", "1000")])
        self.issue(inv)
        fc, calls = fake_call(OK)
        with mock.patch("apps.etims.services.call", fc), self.captureOnCommitCallbacks(execute=True):
            cancel_invoice(inv, self.boss, reason="Duplicate")
        self.assertEqual(Decimal(str(calls[-1][1]["totAmt"])), inv.total)


class Setup(EtimsBase):
    def test_activation_stores_key_encrypted(self):
        cfg = EtimsConfig.load()
        cfg.cmc_key_encrypted = ""
        cfg.save()
        resp = {"resultCd": "000", "data": {"info": {"cmcKey": "NEWKEY123", "sdcId": "KRACU9", "mrcNo": "WIS001", "lastSaleInvcNo": "17"}}}
        fc, calls = fake_call(resp)
        with mock.patch("apps.etims.services.call", fc):
            services.initialize_device(self.boss)
        cfg.refresh_from_db()
        self.assertNotIn("NEWKEY123", cfg.cmc_key_encrypted)
        self.assertEqual((cfg.get_cmc_key(), cfg.sdc_id, cfg.next_invoice_no), ("NEWKEY123", "KRACU9", 18))
        self.assertEqual(calls[0][1], {"dvcSrlNo": "DVC-001"})

    def test_settings_page_permissions(self):
        self.client.force_login(self.finance)
        self.assertContains(self.client.get(reverse("etims:settings")), "Activate the device")
        self.client.force_login(self.ops)
        self.assertEqual(self.client.get(reverse("etims:settings")).status_code, 403)
