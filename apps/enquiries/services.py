"""Enquiry business logic, kept out of the views."""
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.models import WebsiteSetting
from apps.core.utils import get_client_ip, send_templated_email
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles


def submit_quote_request(form, request):
    """Persist a validated public quote request and trigger notifications."""
    enquiry = form.save(commit=False)
    enquiry.consent_given = True
    enquiry.consent_at = timezone.now()
    enquiry.ip_address = get_client_ip(request) or None
    enquiry.user_agent = request.META.get("HTTP_USER_AGENT", "")[:300]
    if enquiry.attachment:
        enquiry.attachment_original_name = enquiry.attachment.name[:255]
    enquiry.save()

    transaction.on_commit(lambda: _after_submit(enquiry.pk))
    return enquiry


def _after_submit(enquiry_pk):
    from .models import Enquiry

    enquiry = Enquiry.objects.select_related("service").get(pk=enquiry_pk)
    title = f"New enquiry {enquiry.reference} — {enquiry.service.short_title}"
    message = f"{enquiry.full_name} ({enquiry.get_country_display()}) requested a quote for {enquiry.service.name}."
    recipients = notify_roles(
        [Role.SALES, Role.MANAGING_DIRECTOR, Role.OPERATIONS_MANAGER],
        category=Notification.Category.ENQUIRY,
        title=title,
        message=message,
        link=f"/dashboard/enquiries/{enquiry.public_id}/",
    )

    site = WebsiteSetting.load()
    staff_emails = set(site.notification_email_list) | {u.email for u in recipients if u.email}
    if staff_emails:
        send_templated_email(
            f"[Enquiry] {enquiry.reference} — {enquiry.service.name}",
            "emails/enquiry_staff_alert.html",
            {"enquiry": enquiry},
            sorted(staff_emails),
            reply_to=[enquiry.email],
        )
    send_templated_email(
        f"We received your enquiry — {enquiry.reference}",
        "emails/enquiry_acknowledgement.html",
        {"enquiry": enquiry},
        enquiry.email,
    )
