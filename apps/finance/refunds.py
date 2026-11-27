"""
Refunds and payment reconciliation.

Rules:
  * A refund is always against one recorded payment and never more than what
    is left of it after earlier refunds (open or completed).
  * The person who approves must not be the person who asked.
  * Paystack payments are refunded through Paystack (asynchronous: the
    refund.processed / refund.failed webhook, or a re-check, completes it).
  * Only completed refunds change the invoice's amount paid.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Sum
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.money import ZERO, q2
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles

from .models import Payment, PaymentMethod, PaystackTransaction, Refund

logger = logging.getLogger(__name__)


def refundable(payment, exclude=None):
    qs = payment.refunds.exclude(status__in=[Refund.Status.REJECTED, Refund.Status.FAILED])
    if exclude:
        qs = qs.exclude(pk=exclude.pk)
    return max(q2(payment.amount - (qs.aggregate(s=Sum("amount"))["s"] or ZERO)), ZERO)


def refunded_total(invoice):
    return q2(Refund.objects.filter(invoice=invoice, status=Refund.Status.COMPLETED).aggregate(s=Sum("amount"))["s"] or ZERO)


def _is_paystack(payment):
    return payment.method == PaymentMethod.PAYSTACK and payment.channel == Payment.Channel.GATEWAY and bool(payment.transaction_reference)


def _tell_finance(title, message, refund):
    transaction.on_commit(lambda: notify_roles([Role.FINANCE, Role.MANAGING_DIRECTOR], category=Notification.Category.PAYMENT,
                                               title=title, message=message, link=f"/dashboard/refunds/{refund.public_id}/"))


@transaction.atomic
def request_refund(*, payment, amount, reason, user, method=None, cancel_invoice=False, request=None):
    payment = Payment.objects.select_for_update().select_related("invoice", "currency").get(pk=payment.pk)
    amount = q2(Decimal(amount))
    if payment.is_archived:
        raise ValidationError("This payment has been archived.")
    if amount <= 0:
        raise ValidationError("Enter an amount greater than zero.")
    left = refundable(payment)
    if amount > left:
        raise ValidationError(f"Only {payment.currency.code} {left:,.2f} of this payment can still be refunded.")
    if not reason.strip():
        raise ValidationError("Give the reason for the refund.")
    if method is None:
        method = Refund.Method.PAYSTACK if _is_paystack(payment) else Refund.Method.MANUAL
    if method == Refund.Method.PAYSTACK and not _is_paystack(payment):
        raise ValidationError("Only payments made online through Paystack can be refunded through Paystack.")
    refund = Refund.objects.create(payment=payment, invoice=payment.invoice, amount=amount, currency=payment.currency,
                                   method=method, reason=reason.strip()[:2000], requested_by=user, cancel_invoice=cancel_invoice)
    log_action(AuditLog.Action.CREATED, request=request, user=user, obj=refund,
               details={"payment": payment.reference, "amount": str(amount), "method": method})
    _tell_finance(f"Refund to approve: {payment.currency.code} {amount:,.2f}",
                  f"{refund.reference} on {payment.invoice.number}. Requested by {user.get_full_name() or user.username}.", refund)
    return refund


@transaction.atomic
def approve_refund(refund, user, request=None):
    from . import paystack
    refund = Refund.objects.select_for_update().select_related("payment", "currency").get(pk=refund.pk)
    if refund.status != Refund.Status.REQUESTED:
        raise ValidationError("This refund has already been decided.")
    if refund.requested_by_id == user.pk:
        raise ValidationError("A different person must approve a refund you requested.")
    if refund.amount > refundable(refund.payment, exclude=refund):
        raise ValidationError("The payment no longer has enough left to refund this amount.")
    refund.approved_by, refund.approved_at = user, timezone.now()
    if refund.method == Refund.Method.PAYSTACK:
        try:
            data = paystack._api("POST", "/refund", json={
                "transaction": refund.payment.transaction_reference, "amount": paystack.to_subunit(refund.amount),
                "currency": refund.currency.code, "merchant_note": f"{refund.reference}: {refund.reason[:150]}"})
        except paystack.PaystackError as exc:
            refund.status, refund.gateway_status, refund.note = Refund.Status.FAILED, "error", str(exc)[:300]
            refund.save()
            log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=refund, details={"to": "failed", "error": str(exc)[:200]})
            return refund
        refund.gateway_id = str(data.get("id") or "")[:60]
        refund.gateway_status = (data.get("status") or "pending")[:40]
        refund.gateway_payload = {k: data.get(k) for k in ("id", "status", "amount", "currency", "refunded_at", "expected_at")}
        refund.status = Refund.Status.PROCESSING
        refund.save()
        if refund.gateway_status == "processed":
            _complete(refund, user, request=request)
    else:
        refund.status = Refund.Status.APPROVED
        refund.save()
    log_action(AuditLog.Action.APPROVED, request=request, user=user, obj=refund, details={"status": refund.status})
    return refund


@transaction.atomic
def reject_refund(refund, user, note, request=None):
    refund = Refund.objects.select_for_update().get(pk=refund.pk)
    if refund.status != Refund.Status.REQUESTED:
        raise ValidationError("This refund has already been decided.")
    refund.status, refund.approved_by, refund.approved_at, refund.note = Refund.Status.REJECTED, user, timezone.now(), (note or "")[:300]
    refund.save()
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=refund, details={"to": "rejected"})
    return refund


@transaction.atomic
def mark_manual_paid(refund, user, transaction_reference, request=None):
    refund = Refund.objects.select_for_update().get(pk=refund.pk)
    if refund.status != Refund.Status.APPROVED or refund.method != Refund.Method.MANUAL:
        raise ValidationError("Only approved manual refunds can be marked as paid back.")
    if not transaction_reference.strip():
        raise ValidationError("Enter the M-Pesa code or bank reference of the refund.")
    refund.transaction_reference = transaction_reference.strip()[:100]
    refund.save(update_fields=["transaction_reference", "updated_at"])
    return _complete(refund, user, request=request)


def _complete(refund, user=None, request=None):
    from apps.invoices.models import Invoice
    from apps.invoices.services import refresh_payment_status
    refund.status, refund.completed_at = Refund.Status.COMPLETED, timezone.now()
    refund.save(update_fields=["status", "completed_at", "updated_at"])
    inv = Invoice.objects.select_for_update().get(pk=refund.invoice_id)
    refresh_payment_status(inv)
    if refund.cancel_invoice and inv.amount_paid <= ZERO and inv.status != Invoice.Status.CANCELLED:
        inv.status = Invoice.Status.CANCELLED
        inv.save(update_fields=["status", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=refund,
               details={"to": "completed", "invoice": inv.number, "invoice_paid_now": str(inv.amount_paid)})
    _flag_payouts(refund)
    from apps.etims.services import queue_credit_note
    queue_credit_note(inv, refund.amount, user, refund=refund)
    _tell_finance(f"Refund completed: {refund.currency.code} {refund.amount:,.2f}", f"{refund.reference} on {inv.number}.", refund)
    transaction.on_commit(lambda: send_refund_email(refund.pk))
    return refund


def send_refund_email(refund_pk):
    """Tell the customer their refund is done (the refund policy promises this)."""
    from apps.core.utils import send_templated_email
    refund = Refund.objects.select_related("payment", "invoice", "currency").filter(pk=refund_pk).first()
    if not refund:
        return
    payment = refund.payment
    recipients = sorted({e.lower() for e in (payment.receipt_email, payment.client.email) if e})
    if not recipients:
        return
    try:
        send_templated_email(f"Refund {refund.reference} completed", "emails/refund_completed.html",
                             {"refund": refund, "payment": payment}, recipients)
    except Exception:  # an email failure must never undo a completed refund
        logger.exception("Refund email failed for %s", refund.reference)


def _flag_payouts(refund):
    """A technician payout on a job whose invoice was refunded must be checked before it's paid."""
    from apps.network.models import Payout
    for p in Payout.objects.filter(job__invoice_id=refund.invoice_id, status=Payout.Status.PENDING):
        p.basis = (p.basis + f" · CHECK: invoice refunded ({refund.reference})")[:120]
        p.save(update_fields=["basis", "updated_at"])


@transaction.atomic
def apply_gateway_event(event, data):
    """Handle Paystack refund.processed / refund.failed / refund.pending webhooks."""
    t = data.get("transaction")
    tx = data.get("transaction_reference") or (t.get("reference") if isinstance(t, dict) else "")
    rid = str(data.get("id") or data.get("refund_reference") or "")
    qs = Refund.objects.select_for_update().filter(status=Refund.Status.PROCESSING)
    refund = qs.filter(gateway_id=rid).first() if rid else None
    if not refund and tx:
        refund = qs.filter(payment__transaction_reference=tx).order_by("created_at").first()
    if not refund:
        logger.warning("Paystack refund event for unknown refund (%s / %s)", rid, tx)
        return None
    refund.gateway_status = (data.get("status") or event.split(".")[-1])[:40]
    refund.save(update_fields=["gateway_status", "updated_at"])
    if event == "refund.processed" or refund.gateway_status == "processed":
        return _complete(refund)
    if event == "refund.failed" or refund.gateway_status == "failed":
        refund.status = Refund.Status.FAILED
        refund.save(update_fields=["status", "updated_at"])
        _tell_finance(f"Paystack refund failed: {refund.reference}", "Pay the customer back manually or retry.", refund)
    return refund


def recheck_refund(refund):
    """Ask Paystack for the refund's current state (for the reconciliation job)."""
    from . import paystack
    if refund.status != Refund.Status.PROCESSING or not refund.gateway_id:
        return refund
    data = paystack._api("GET", f"/refund/{refund.gateway_id}")
    status = (data.get("status") or "").lower()
    if status == "processed":
        return apply_gateway_event("refund.processed", data | {"id": refund.gateway_id})
    if status == "failed":
        return apply_gateway_event("refund.failed", data | {"id": refund.gateway_id})
    return refund


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------
def reconciliation(days=60):
    """Everything in the money records that doesn't add up. Each item: kind, severity, title, detail, link."""
    from apps.invoices.models import Invoice
    from apps.network.models import FieldJob, Payout
    since = timezone.now() - timedelta(days=days)
    items = []

    def add(kind, severity, title, detail, link):
        items.append({"kind": kind, "severity": severity, "title": title, "detail": detail, "link": link})

    for t in PaystackTransaction.objects.filter(created_at__gte=since, status=PaystackTransaction.Status.MISMATCH).select_related("invoice"):
        add("gateway", "bad", f"Paystack payment not applied: {t.reference}",
            f"{t.currency} {t.amount:,.2f} on {t.invoice.number}. {t.gateway_response or 'Amount or currency did not match.'}",
            f"/dashboard/invoices/{t.invoice.public_id}/")
    for t in PaystackTransaction.objects.filter(status=PaystackTransaction.Status.SUCCESS, payment__isnull=True).select_related("invoice"):
        add("gateway", "bad", f"Successful Paystack charge with no receipt: {t.reference}", f"{t.currency} {t.amount:,.2f} on {t.invoice.number}.",
            f"/dashboard/invoices/{t.invoice.public_id}/")
    stale = PaystackTransaction.objects.filter(status=PaystackTransaction.Status.INITIALIZED, created_at__gte=since,
                                               created_at__lte=timezone.now() - timedelta(hours=2)).count()
    if stale:
        add("gateway", "warn", f"{stale} online checkout{'s' if stale != 1 else ''} never confirmed",
            "Customers who started paying but no result came back. Re-check with Paystack to catch missed payments.", "?recheck=1")
    gw = Payment.objects.filter(is_archived=False, channel=Payment.Channel.GATEWAY, gateway_name="paystack", created_at__gte=since,
                                paystack__isnull=True)
    for p in gw.select_related("invoice"):
        add("gateway", "warn", f"Online receipt without a Paystack record: {p.reference}", f"Invoice {p.invoice.number}.",
            f"/dashboard/invoices/{p.invoice.public_id}/")
    from django.db.models.functions import Upper
    dupes = (Payment.objects.filter(is_archived=False).exclude(transaction_reference="")
             .annotate(code=Upper("transaction_reference")).values("code").annotate(n=Count("id")).filter(n__gt=1))
    for row in dupes:
        add("duplicate", "bad", f"Transaction code used more than once: {row['code']}",
            "The same M-Pesa or bank reference is on several receipts. Check it isn't one payment recorded twice.",
            f"/dashboard/payments/?q={row['code']}")
    for inv in Invoice.objects.exclude(status__in=[Invoice.Status.DRAFT]).filter(updated_at__gte=since).prefetch_related("payments"):
        paid = sum((p.amount for p in inv.payments.all() if not p.is_archived), ZERO) - refunded_total(inv)
        if q2(paid) != q2(inv.amount_paid):
            add("invoice", "bad", f"Amount paid out of step on {inv.number}",
                f"Receipts less refunds = {paid:,.2f}, invoice shows {inv.amount_paid:,.2f}. Open and re-save to correct.",
                f"/dashboard/invoices/{inv.public_id}/")
    for j in FieldJob.objects.filter(status__in=["paid", "in_progress", "completed", "confirmed"], invoice__isnull=False,
                                     allow_work_before_payment=False).exclude(invoice__status=Invoice.Status.PAID).select_related("invoice")[:100]:
        add("job", "warn", f"Job {j.reference} is marked paid but its invoice isn't",
            f"Invoice {j.invoice.number} is {j.invoice.get_status_display().lower()}. A refund or reversed payment may explain it.",
            f"/dashboard/network/jobs/{j.public_id}/")
    for p in Payout.objects.filter(status=Payout.Status.PENDING).exclude(job__invoice__status=Invoice.Status.PAID).select_related("job"):
        add("payout", "bad", f"Payout {p.reference} pending on a job that is no longer fully paid",
            f"Job {p.job.reference}. Don't pay the technician until this is resolved.", "/dashboard/network/payouts/")
    for r in Refund.objects.filter(status=Refund.Status.PROCESSING, updated_at__lte=timezone.now() - timedelta(days=5)):
        add("refund", "warn", f"Paystack refund {r.reference} still processing after 5 days", "Re-check it with Paystack.",
            f"/dashboard/refunds/{r.public_id}/")
    for r in Refund.objects.filter(status=Refund.Status.APPROVED, approved_at__lte=timezone.now() - timedelta(days=2)):
        add("refund", "warn", f"Approved refund {r.reference} not yet paid back", "Pay the customer and record the reference.",
            f"/dashboard/refunds/{r.public_id}/")
    order = {"bad": 0, "warn": 1}
    items.sort(key=lambda i: order.get(i["severity"], 2))
    return items


def recheck_stale_checkouts(days=7, limit=50):
    """Verify checkouts that never reported back. Picks up payments whose callback and webhook were both missed."""
    from . import paystack
    if not paystack.is_configured():
        return {"checked": 0, "recovered": 0}
    since = timezone.now() - timedelta(days=days)
    qs = PaystackTransaction.objects.filter(status=PaystackTransaction.Status.INITIALIZED, created_at__gte=since,
                                            created_at__lte=timezone.now() - timedelta(minutes=30)).order_by("created_at")[:limit]
    checked = recovered = 0
    for t in qs:
        checked += 1
        try:
            data = paystack.verify(t.reference)
        except paystack.PaystackError:
            continue
        if data.get("status") in ("success", "failed", "abandoned"):
            txn = paystack.process_verified(data)
            recovered += int(bool(txn and txn.status == PaystackTransaction.Status.SUCCESS))
    for r in Refund.objects.filter(status=Refund.Status.PROCESSING):
        try:
            recheck_refund(r)
        except paystack.PaystackError:
            pass
    return {"checked": checked, "recovered": recovered}
