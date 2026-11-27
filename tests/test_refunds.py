"""Refunds (two-person approval, Paystack and manual) and payment reconciliation."""
import hashlib
import hmac
import json
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import override_settings
from django.urls import reverse

from apps.accounts.models import Role
from apps.finance import refunds
from apps.finance.models import Payment, Refund
from apps.finance.services import record_payment
from apps.network import services

from .test_network import Base, user

FAKE_KEY = "sk_test_not_a_real_key"


class Refunds(Base):
    def setUp(self):
        super().setUp()
        self.finance2 = user("counter2", Role.FINANCE)
        self.payment = self.paid_invoice()
        self.inv = self.payment.invoice

    def paid_invoice(self, email="g@example.com"):
        from apps.clients.models import Client
        from apps.invoices.models import Invoice, InvoiceItem
        from apps.invoices.services import issue_invoice, recalculate
        from django.utils import timezone
        c = Client.objects.create(name="Grace", email=email, phone="0711", country=self.ke)
        inv = Invoice.objects.create(client=c, country=self.ke, currency=self.ke.currency, due_date=timezone.localdate(), created_by=self.boss)
        InvoiceItem.objects.create(invoice=inv, description="Work", quantity=1, unit_price=Decimal("5000"))
        recalculate(inv)
        issue_invoice(inv, self.boss, send_email=False)
        return record_payment(invoice=inv, amount=inv.total, method="mpesa", user=self.finance,
                              transaction_reference="MPESA1" if email == "g@example.com" else "MPESA2")

    def test_manual_refund_needs_second_person_and_updates_invoice(self):
        r = refunds.request_refund(payment=self.payment, amount=Decimal("1000"), reason="Overcharged", user=self.finance)
        self.assertEqual(r.method, "manual")
        with self.assertRaises(ValidationError):
            refunds.approve_refund(r, self.finance)  # same person
        refunds.approve_refund(r, self.finance2)
        r.refresh_from_db()
        self.assertEqual(r.status, "approved")
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.status, "paid")  # not reduced until paid back
        with self.assertRaises(ValidationError):
            refunds.mark_manual_paid(r, self.finance2, "")
        refunds.mark_manual_paid(r, self.finance2, "QWERTY12")
        self.inv.refresh_from_db()
        self.assertEqual(self.inv.amount_paid, self.payment.amount - Decimal("1000"))
        self.assertNotEqual(self.inv.status, "paid")
        # can't refund more than what's left
        with self.assertRaises(ValidationError):
            refunds.request_refund(payment=self.payment, amount=self.payment.amount, reason="again", user=self.finance)

    def test_customer_is_emailed_when_refund_completes(self):
        from django.core import mail
        r = refunds.request_refund(payment=self.payment, amount=Decimal("1000"), reason="Paid twice", user=self.finance)
        refunds.approve_refund(r, self.finance2)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            refunds.mark_manual_paid(r, self.finance2, "BACK99")
        sent = [m for m in mail.outbox if "g@example.com" in m.to and r.reference in m.subject]
        self.assertEqual(len(sent), 1)
        self.assertIn("BACK99", sent[0].alternatives[0][0] if sent[0].alternatives else sent[0].body)

    def test_paystack_refund_completes_on_webhook(self):
        Payment.objects.filter(pk=self.payment.pk).update(method="paystack", channel="gateway", gateway_name="paystack",
                                                          transaction_reference="KPP-TX-1")
        self.payment.refresh_from_db()
        r = refunds.request_refund(payment=self.payment, amount=self.payment.amount, reason="Job cancelled", user=self.finance,
                                   cancel_invoice=True)
        self.assertEqual(r.method, "paystack")
        with mock.patch("apps.finance.paystack._api", return_value={"id": 991, "status": "pending"}) as api:
            refunds.approve_refund(r, self.finance2)
        self.assertEqual(api.call_args.args[:2], ("POST", "/refund"))
        self.assertEqual(api.call_args.kwargs["json"]["amount"], int(self.payment.amount * 100))
        r.refresh_from_db()
        self.assertEqual((r.status, r.gateway_id), ("processing", "991"))
        body = json.dumps({"event": "refund.processed", "data": {"id": 991, "status": "processed",
                                                                 "transaction_reference": "KPP-TX-1"}}).encode()
        sig = hmac.new(FAKE_KEY.encode(), body, hashlib.sha512).hexdigest()
        with override_settings(PAYSTACK_SECRET_KEY=FAKE_KEY):
            resp = self.client.post(reverse("portal:paystack_webhook"), body, content_type="application/json",
                                    HTTP_X_PAYSTACK_SIGNATURE=sig)
        self.assertEqual(resp.status_code, 200)
        r.refresh_from_db()
        self.inv.refresh_from_db()
        self.assertEqual(r.status, "completed")
        self.assertEqual(self.inv.amount_paid, 0)
        self.assertEqual(self.inv.status, "cancelled")

    def test_paystack_error_marks_failed(self):
        from apps.finance.paystack import PaystackError
        Payment.objects.filter(pk=self.payment.pk).update(method="paystack", channel="gateway", transaction_reference="KPP-TX-2")
        self.payment.refresh_from_db()
        r = refunds.request_refund(payment=self.payment, amount=Decimal("10"), reason="x", user=self.finance)
        with mock.patch("apps.finance.paystack._api", side_effect=PaystackError("Transaction has been fully reversed")):
            refunds.approve_refund(r, self.finance2)
        r.refresh_from_db()
        self.assertEqual(r.status, "failed")
        self.assertEqual(refunds.refundable(self.payment), self.payment.amount)  # failed refunds free the amount again

    def test_screens_and_permissions(self):
        self.client.force_login(self.finance)
        r = self.client.post(reverse("money:refund_new", args=[self.payment.public_id]),
                             {"amount": "500", "method": "manual", "reason": "Goodwill"})
        self.assertEqual(r.status_code, 302)
        refund = Refund.objects.get()
        h = self.client.get(reverse("money:refund", args=[refund.public_id])).content.decode()
        self.assertIn("approve a refund you requested", h)
        self.client.post(reverse("money:refund", args=[refund.public_id]), {"action": "approve"})
        refund.refresh_from_db()
        self.assertEqual(refund.status, "requested")
        self.client.force_login(self.finance2)
        self.assertContains(self.client.get(reverse("money:refunds")), "waiting for your approval")
        self.client.post(reverse("money:refund", args=[refund.public_id]), {"action": "approve"})
        refund.refresh_from_db()
        self.assertEqual(refund.status, "approved")
        self.assertEqual(self.client.get(reverse("money:reconciliation")).status_code, 200)
        self.assertContains(self.client.get(reverse("dashboard:invoices_detail", args=[self.inv.public_id])), refund.reference)
        self.client.force_login(self.ops)
        self.assertEqual(self.client.get(reverse("money:refunds")).status_code, 403)

    def test_reconciliation_spots_problems(self):
        # same M-Pesa code used twice
        from apps.clients.models import Client
        other = self.paid_invoice("other@example.com")
        Payment.objects.filter(pk=other.pk).update(method="bank_transfer", transaction_reference="mpesa1")
        # a payout pending on a job whose invoice was refunded
        job = services.dispatch_job(professional=self.pro, user=self.ops, customer_name="A", customer_phone="0711000000",
                                    town=self.maralal, location_detail="x", description="y", service_type="electrical")
        from apps.network.models import FieldJob, Payout
        FieldJob.objects.filter(pk=job.pk).update(status="confirmed", invoice=self.inv)
        Payout.objects.create(professional=self.pro, job=job, currency=self.ke.currency, job_amount=Decimal("5000"), amount=Decimal("1500"))
        r = refunds.request_refund(payment=self.payment, amount=Decimal("100"), reason="x", user=self.finance)
        refunds.approve_refund(r, self.finance2)
        refunds.mark_manual_paid(r, self.finance2, "BACK1")
        titles = " | ".join(i["title"] for i in refunds.reconciliation())
        self.assertIn("Transaction code used more than once: MPESA1", titles)
        self.assertIn("Payout", titles)
        self.assertIn("marked paid but its invoice isn't", titles)
        self.assertIn("CHECK: invoice refunded", Payout.objects.get().basis)
        call_command("reconcile_payments", "--no-gateway", verbosity=0)

    def test_analytics_page_and_new_reports(self):
        r = refunds.request_refund(payment=self.payment, amount=Decimal("1000"), reason="x", user=self.finance)
        refunds.approve_refund(r, self.finance2)
        refunds.mark_manual_paid(r, self.finance2, "BACK2")
        from apps.dashboard import business
        data = business.build(12)
        kes = next(m for m in data["money"] if m["code"] == "KES")
        self.assertEqual(kes["net"], self.payment.amount - Decimal("1000"))
        self.assertEqual(kes["refunded"], Decimal("1000"))
        self.client.force_login(self.finance)
        h = self.client.get(reverse("dashboard:analytics")).content.decode()
        self.assertIn("Net revenue", h)
        self.assertIn("analytics-data", h)
        for key in ("refunds", "performance"):
            self.assertEqual(self.client.get(reverse("dashboard:reports_view", args=[key])).status_code, 200, key)
        self.client.force_login(self.ops)
        for key in ("warranty", "plans", "performance"):
            self.assertEqual(self.client.get(reverse("dashboard:reports_view", args=[key])).status_code, 200, key)
        self.assertEqual(self.client.get(reverse("dashboard:reports_view", args=["refunds"])).status_code, 403)
        self.client.force_login(self.tech_user)
        self.assertEqual(self.client.get(reverse("dashboard:analytics")).status_code, 403)
