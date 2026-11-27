"""Payment recording rules."""
from django.core.exceptions import ValidationError
from django.db import transaction

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.money import q2
from apps.invoices.models import Invoice
from apps.invoices.services import refresh_payment_status
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles

from .models import Payment

PAYER_FIELDS = ("name", "email", "phone", "organisation", "tax_pin")


@transaction.atomic
def record_payment(*, invoice, amount, method, user, payment_date=None, transaction_reference="", notes="", request=None,
                   channel=Payment.Channel.MANUAL, gateway_name="", gateway_status="", gateway_payload=None, send_receipt=True,
                   payer=None):
    """
    Manually record a payment against an invoice. The payment always takes
    the invoice's currency (no conversion) and cannot exceed the balance.
    """
    invoice = Invoice.objects.select_for_update().get(pk=invoice.pk)
    amount = q2(amount)
    if invoice.status in (Invoice.Status.DRAFT, Invoice.Status.CANCELLED):
        raise ValidationError("Payments can only be recorded against issued invoices.")
    if amount <= 0:
        raise ValidationError("Payment amount must be greater than zero.")
    if amount > invoice.outstanding:
        raise ValidationError(
            f"Payment of {amount} exceeds the outstanding balance of {invoice.outstanding} {invoice.currency.code}."
        )
    kwargs = {}
    if payment_date:
        kwargs["payment_date"] = payment_date
    payment = Payment.objects.create(
        client=invoice.client, invoice=invoice, amount=amount, currency=invoice.currency, method=method,
        transaction_reference=transaction_reference.strip(), notes=notes, recorded_by=user, channel=channel,
        gateway_name=gateway_name, gateway_status=gateway_status, gateway_payload=gateway_payload,
        **{f"payer_{k}": (v or "")[:200] for k, v in (payer or {}).items() if k in PAYER_FIELDS}, **kwargs,
    )
    refresh_payment_status(invoice)
    log_action(AuditLog.Action.PAYMENT_RECORDED, request=request, user=user, obj=payment,
               details={"invoice": invoice.number, "amount": str(amount), "currency": invoice.currency.code})
    transaction.on_commit(lambda: notify_roles(
        [Role.FINANCE, Role.MANAGING_DIRECTOR], category=Notification.Category.PAYMENT,
        title=f"Payment recorded: {invoice.currency.symbol} {amount:,.2f} on {invoice.number}",
        link=f"/dashboard/invoices/{invoice.public_id}/",
    ))
    if send_receipt:
        transaction.on_commit(lambda: send_receipt_email(payment))
    return payment


def send_receipt_email(payment):
    from apps.core.utils import send_templated_email
    from apps.reports.pdf import filename, receipt_pdf

    payment.refresh_from_db()
    from django.conf import settings

    recipients = sorted({e.lower() for e in (payment.receipt_email, payment.client.email) if e})
    pdf = receipt_pdf(payment)
    attachment = [(filename("Receipt", payment.reference), pdf, "application/pdf")]
    send_templated_email(
        f"Receipt {payment.reference} — payment for invoice {payment.invoice.number}", "emails/payment_receipt.html",
        {"payment": payment, "receipt_url": settings.SITE_URL.rstrip("/") + receipt_link(payment)}, recipients,
        attachments=attachment,
    )
    send_company_copy(payment, attachment)


def send_company_copy(payment, attachment=None):
    """Every receipt a customer gets is also sent to the company, so no receipt exists that the office hasn't seen."""
    from django.conf import settings

    from apps.core.models import WebsiteSetting
    from apps.core.utils import send_templated_email

    copy_to = WebsiteSetting.load().receipt_copy_list
    if not copy_to:
        return False
    if attachment is None:
        from apps.reports.pdf import filename, receipt_pdf
        attachment = [(filename("Receipt", payment.reference), receipt_pdf(payment), "application/pdf")]
    job = payment.invoice.field_jobs.select_related("professional").first() if hasattr(payment.invoice, "field_jobs") else None
    return send_templated_email(
        f"[Company copy] Receipt {payment.reference} — {payment.currency.code} {payment.amount:,.2f}", "emails/receipt_copy.html",
        {"payment": payment, "job": job,
         "dashboard_url": settings.SITE_URL.rstrip("/") + f"/dashboard/invoices/{payment.invoice.public_id}/"},
        copy_to, attachments=attachment,
    )


def verify_receipt(reference, amount=None, ip=None):
    """
    Check a receipt someone has presented. Every check is logged and the
    finance team is told, so the company sees every receipt a customer shows.
    Returns (genuine, payment_or_None, message_key).
    """
    from decimal import Decimal, InvalidOperation

    from apps.network.models import ReceiptCheck

    ref = (reference or "").strip().upper()
    amt = None
    if amount not in (None, ""):
        try:
            amt = Decimal(str(amount).replace(",", "")).quantize(Decimal("0.01"))
        except (InvalidOperation, ValueError):
            amt = None
    payment = Payment.objects.filter(reference__iexact=ref, is_archived=False).select_related("invoice", "currency", "client").first() if ref else None
    genuine = bool(payment) and (amt is None or amt == payment.amount)
    reason = "genuine" if genuine else ("amount_mismatch" if payment else "not_found")
    ReceiptCheck.objects.create(reference=ref[:60], amount=amt, payment=payment, genuine=genuine, ip_address=ip)
    title = (f"Receipt checked: {ref} is genuine" if genuine else
             f"Warning: receipt {ref or '(blank)'} failed verification ({reason.replace('_', ' ')})")
    transaction.on_commit(lambda: notify_roles(
        [Role.FINANCE, Role.MANAGING_DIRECTOR], category=Notification.Category.PAYMENT, title=title,
        message=(f"Amount entered: {amt}" if amt is not None else "No amount entered"),
        link=(f"/dashboard/invoices/{payment.invoice.public_id}/" if payment else "/dashboard/network/integrity/"),
    ))
    return genuine, payment, reason


def receipt_link(payment):
    """Signed, non-guessable link to view and download a receipt without signing in."""
    from django.core import signing
    from django.urls import reverse

    return reverse("portal:receipt", args=[signing.dumps(str(payment.public_id), salt="receipt")])


def receipt_breakdown(payment):
    """Figures shown on a detailed receipt: what was paid before this receipt and the balance after it."""
    from decimal import Decimal
    inv = payment.invoice
    earlier = inv.payments.filter(is_archived=False, created_at__lt=payment.created_at)
    paid_before = sum((x.amount for x in earlier), Decimal("0"))
    return {"paid_before": paid_before, "balance_after": max(inv.total - paid_before - payment.amount, Decimal("0"))}
