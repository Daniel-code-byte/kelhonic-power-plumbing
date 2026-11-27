"""Quotation business rules: totals, approval workflow and revisions."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone

from apps.accounts.permissions import Perm, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.money import calculate_totals

from .models import Quotation, QuotationRevision

S = Quotation.Status

# Allowed status transitions. Anything not listed is rejected.
TRANSITIONS = {
    S.DRAFT: {S.PENDING_APPROVAL},
    S.PENDING_APPROVAL: {S.APPROVED, S.DRAFT},
    S.APPROVED: {S.SENT, S.DRAFT},
    S.SENT: {S.ACCEPTED, S.REJECTED, S.EXPIRED, S.DRAFT},
    S.ACCEPTED: set(),
    S.REJECTED: {S.DRAFT},
    S.EXPIRED: {S.DRAFT},
}


def recalculate(quotation, save=True):
    totals = calculate_totals(
        [(i.quantity, i.unit_price) for i in quotation.items.all()], quotation.discount, quotation.tax_rate
    )
    quotation.discount = totals.discount
    quotation.subtotal = totals.subtotal
    quotation.tax_amount = totals.tax_amount
    quotation.grand_total = totals.grand_total
    if save:
        quotation.save(update_fields=["discount", "subtotal", "tax_amount", "grand_total", "updated_at"])
    return totals


def default_tax_rate(country):
    """Tax rate comes from the editable country configuration — never hardcoded."""
    return country.default_tax_rate


def snapshot(quotation):
    return {
        "number": quotation.number,
        "status": quotation.status,
        "currency": quotation.currency.code,
        "tax_rate": str(quotation.tax_rate),
        "discount": str(quotation.discount),
        "subtotal": str(quotation.subtotal),
        "tax_amount": str(quotation.tax_amount),
        "grand_total": str(quotation.grand_total),
        "items": [
            {"description": i.description, "quantity": str(i.quantity), "unit": i.unit, "unit_price": str(i.unit_price)}
            for i in quotation.items.all()
        ],
    }


@transaction.atomic
def change_status(quotation, new_status, user, *, request=None, reason=""):
    if new_status not in TRANSITIONS.get(quotation.status, set()):
        raise ValidationError(
            f"A quotation cannot move from {quotation.get_status_display()} to {S(new_status).label}."
        )
    if new_status == S.APPROVED and not has_perm(user, Perm.APPROVE_QUOTATIONS):
        raise PermissionDenied("You are not authorised to approve quotations.")
    if new_status == S.PENDING_APPROVAL and not quotation.items.exists():
        raise ValidationError("Add at least one line item before submitting for approval.")

    old = quotation.status
    now = timezone.now()
    if new_status == S.DRAFT and old != S.PENDING_APPROVAL:
        # Re-opening an approved/sent quotation creates a recorded revision.
        QuotationRevision.objects.create(
            quotation=quotation, revision_number=quotation.revision, snapshot=snapshot(quotation),
            reason=reason, changed_by=user,
        )
        quotation.revision += 1
        quotation.approved_by = None
        quotation.approved_at = None
    if new_status == S.APPROVED:
        quotation.approved_by, quotation.approved_at = user, now
    if new_status == S.SENT:
        quotation.sent_at = now
    if new_status in (S.ACCEPTED, S.REJECTED):
        quotation.responded_at = now

    quotation.status = new_status
    quotation.save()
    transaction.on_commit(lambda: notify_after_status_change(quotation, new_status, user))
    log_action(
        AuditLog.Action.APPROVED if new_status == S.APPROVED else AuditLog.Action.STATUS_CHANGED,
        request=request, user=user, obj=quotation, details={"from": old, "to": new_status, "reason": reason},
    )
    return quotation


# ---------------------------------------------------------------- notifications & delivery
def notify_after_status_change(quotation, new_status, user):
    """Who needs to know about each workflow step."""
    from apps.accounts.models import Role
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles, notify_users

    link = f"/dashboard/quotations/{quotation.public_id}/"
    if new_status == S.PENDING_APPROVAL:
        notify_roles([Role.MANAGING_DIRECTOR], category=Notification.Category.QUOTATION,
                     title=f"Quotation awaiting approval: {quotation.number}",
                     message=f"{quotation.project_title} — {quotation.currency.symbol} {quotation.grand_total:,.2f}",
                     link=link, email=True)
    elif new_status == S.APPROVED and quotation.prepared_by:
        notify_users([quotation.prepared_by], category=Notification.Category.QUOTATION,
                     title=f"Quotation approved: {quotation.number}", link=link, email=True)
    elif new_status in (S.ACCEPTED, S.REJECTED):
        notify_roles([Role.SALES, Role.MANAGING_DIRECTOR], category=Notification.Category.QUOTATION,
                     title=f"Quotation {S(new_status).label.lower()} by client: {quotation.number}", link=link, email=True)


def send_to_client(quotation, user, request=None):
    """Mark as Sent and email the PDF to the client."""
    from apps.core.utils import send_templated_email
    from apps.reports.pdf import filename, quotation_pdf

    if quotation.status != S.APPROVED:
        raise ValidationError("Only approved quotations can be sent.")
    change_status(quotation, S.SENT, user, request=request)
    send_templated_email(
        f"Quotation {quotation.number} from Kelhonic Power & Plumbing", "emails/quotation_sent.html",
        {"quotation": quotation, "sign_url": __import__("apps.quotations.esign", fromlist=["sign_url"]).sign_url(quotation)},
        quotation.client.email,
        attachments=[(filename("Quotation", quotation.number), quotation_pdf(quotation), "application/pdf")],
    )
    return quotation


def client_respond(quotation, accept, client_user, request=None):
    """Client accepts or rejects a sent quotation from the portal."""
    if quotation.status != S.SENT:
        raise ValidationError("This quotation is not awaiting your response.")
    if quotation.expiry_date < timezone.localdate():
        change_status(quotation, S.EXPIRED, client_user, request=request, reason="Expired before response")
        raise ValidationError("This quotation has expired. Please contact us for an updated quotation.")
    new = S.ACCEPTED if accept else S.REJECTED
    change_status(quotation, new, client_user, request=request, reason="Client response via portal")
    return quotation
