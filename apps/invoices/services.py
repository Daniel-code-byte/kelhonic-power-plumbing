"""Invoice calculations and payment-status derivation."""
from django.db.models import Sum
from django.utils import timezone

from apps.core.money import ZERO, calculate_totals, q2

from .models import Invoice

S = Invoice.Status


def recalculate(invoice, save=True):
    totals = calculate_totals([(i.quantity, i.unit_price) for i in invoice.items.all()], invoice.discount, invoice.tax_rate)
    invoice.discount = totals.discount
    invoice.subtotal = totals.subtotal
    invoice.tax_amount = totals.tax_amount
    invoice.total = totals.grand_total
    if save:
        invoice.save(update_fields=["discount", "subtotal", "tax_amount", "total", "updated_at"])
    refresh_payment_status(invoice)
    return totals


def refresh_payment_status(invoice, today=None):
    """
    Derive amount_paid from recorded payments and set status accordingly.
    Draft and cancelled invoices keep their status.
    """
    today = today or timezone.localdate()
    paid = invoice.payments.filter(is_archived=False).aggregate(s=Sum("amount"))["s"] or ZERO
    refunded = invoice.refunds.filter(status="completed").aggregate(s=Sum("amount"))["s"] or ZERO
    invoice.amount_paid = max(q2(paid - refunded), ZERO)
    if invoice.status not in (S.DRAFT, S.CANCELLED):
        if invoice.total > ZERO and invoice.amount_paid >= invoice.total:
            invoice.status = S.PAID
        elif invoice.due_date < today:
            invoice.status = S.OVERDUE
        elif invoice.amount_paid > ZERO:
            invoice.status = S.PARTIALLY_PAID
        else:
            invoice.status = S.ISSUED
    invoice.save(update_fields=["amount_paid", "status", "updated_at"])
    return invoice


def mark_overdue(today=None):
    """Batch job (cron / management command): flag past-due unpaid invoices."""
    today = today or timezone.localdate()
    qs = Invoice.objects.outstanding().filter(due_date__lt=today).exclude(status=S.OVERDUE)
    return qs.update(status=S.OVERDUE)


# ---------------------------------------------------------------- lifecycle
from datetime import timedelta  # noqa: E402

from django.core.exceptions import ValidationError  # noqa: E402
from django.db import transaction  # noqa: E402

from apps.audit.models import AuditLog  # noqa: E402
from apps.audit.services import log_action  # noqa: E402

from .models import InvoiceItem  # noqa: E402


@transaction.atomic
def invoice_from_quotation(quotation, user, due_days=14, request=None):
    from apps.quotations.models import Quotation

    if quotation.status not in (Quotation.Status.ACCEPTED, Quotation.Status.APPROVED, Quotation.Status.SENT):
        raise ValidationError("Invoices can only be raised from approved, sent or accepted quotations.")
    today = timezone.localdate()
    project = quotation.projects.filter(is_archived=False).first()
    inv = Invoice.objects.create(
        client=quotation.client, quotation=quotation, project=project, country=quotation.country,
        currency=quotation.currency, issue_date=today, due_date=today + timedelta(days=due_days),
        tax_rate=quotation.tax_rate, discount=quotation.discount, created_by=user,
        terms_and_conditions=quotation.terms_and_conditions,
    )
    InvoiceItem.objects.bulk_create([
        InvoiceItem(invoice=inv, description=i.description, quantity=i.quantity, unit=i.unit, unit_price=i.unit_price, order=i.order)
        for i in quotation.items.all()
    ])
    recalculate(inv)
    log_action(AuditLog.Action.CREATED, request=request, user=user, obj=inv, details={"from_quotation": quotation.number})
    return inv


def pay_link(invoice):
    """Signed, non-guessable link that lets the client open the invoice and pay without logging in."""
    from django.core import signing
    from django.urls import reverse

    token = signing.dumps(str(invoice.public_id), salt="invoice-pay")
    return reverse("portal:invoice_pay_link", args=[token])


@transaction.atomic
def issue_invoice(invoice, user, request=None, send_email=True):
    from django.conf import settings

    from apps.core.utils import send_templated_email
    from apps.reports.pdf import filename, invoice_pdf

    if invoice.status != S.DRAFT:
        raise ValidationError("Only draft invoices can be issued.")
    if not invoice.items.exists() or invoice.total <= ZERO:
        raise ValidationError("Add at least one line item before issuing.")
    invoice.status = S.ISSUED
    invoice.issued_at = timezone.now()
    invoice.save(update_fields=["status", "issued_at", "updated_at"])
    refresh_payment_status(invoice)
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=invoice, details={"to": "issued"})
    from apps.etims.services import queue_sale
    queue_sale(invoice, user)  # Kenyan tax invoice to KRA eTIMS, when switched on
    if send_email:
        link = settings.SITE_URL.rstrip("/") + pay_link(invoice)
        transaction.on_commit(lambda: send_templated_email(
            f"Invoice {invoice.number} from Kelhonic Power & Plumbing", "emails/invoice_issued.html",
            {"invoice": invoice, "pay_url": link}, invoice.client.email,
            attachments=[(filename("Invoice", invoice.number), invoice_pdf(invoice), "application/pdf")],
        ))
    return invoice


def cancel_invoice(invoice, user, request=None, reason=""):
    if invoice.payments.filter(is_archived=False).exists():
        raise ValidationError("An invoice with recorded payments cannot be cancelled.")
    invoice.status = S.CANCELLED
    invoice.save(update_fields=["status", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=invoice, details={"to": "cancelled", "reason": reason})
    from apps.etims.services import queue_credit_note
    queue_credit_note(invoice, invoice.total, user)  # reverses the KRA record if the invoice was reported
    return invoice
