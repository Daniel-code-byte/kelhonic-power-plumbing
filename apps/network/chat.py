"""
Chat on a job, between the customer (from their job card, no account needed), the technician (field app) and the
Kelhonic office (dashboard). Everything is kept on the job, so the office can read it if there's a disagreement.

The chat stays open while the job is open and for 7 days after the office confirms it, then becomes read-only.
New messages alert the other side on their phone (web push) when they have alerts on.
"""
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.timesince import timesince

from .models import FieldJob, JobMessage

OPEN_AFTER_CONFIRM = timedelta(days=7)
MAX_LEN = 1000


def is_open(job):
    if job.status in (FieldJob.Status.REJECTED, FieldJob.Status.CANCELLED):
        return False
    if job.status == FieldJob.Status.CONFIRMED:
        return bool(job.confirmed_at and timezone.now() - job.confirmed_at <= OPEN_AFTER_CONFIRM)
    return True


def _who(m):
    if m.sender == JobMessage.Sender.TECHNICIAN:
        return m.job.professional.display_name
    if m.sender == JobMessage.Sender.OFFICE:
        return "Kelhonic office"
    return m.job.customer_name.split(" ")[0] or "Customer"


def payload(job, viewer, since=0):
    """Messages for one side ('customer', 'technician' or 'office'), newest last. Marks them read for that side."""
    qs = job.messages.select_related("job__professional").filter(pk__gt=since)
    msgs = list(qs)
    now = timezone.now()
    if viewer == "customer":
        job.messages.filter(read_by_customer_at__isnull=True).exclude(sender="customer").update(read_by_customer_at=now)
    elif viewer == "technician":
        job.messages.filter(read_by_technician_at__isnull=True).exclude(sender="technician").update(read_by_technician_at=now)
    return {
        "open": is_open(job),
        "messages": [{"id": m.pk, "sender": m.sender, "who": _who(m), "body": m.body, "mine": m.sender == viewer,
                      "at": timezone.localtime(m.created_at).strftime("%d %b, %H:%M"),
                      "ago": timesince(m.created_at).split(",")[0]} for m in msgs],
    }


def unread_for_technician(job):
    return job.messages.filter(read_by_technician_at__isnull=True).exclude(sender="technician").count()


@transaction.atomic
def post(job, sender, body, author=None):
    body = (body or "").strip()
    if not body:
        raise ValidationError("Type a message first.")
    if len(body) > MAX_LEN:
        raise ValidationError(f"Messages can be at most {MAX_LEN} characters.")
    if not is_open(job):
        raise ValidationError("This chat is closed. Please contact the Kelhonic office.")
    now = timezone.now()
    m = JobMessage.objects.create(job=job, sender=sender, author=author if (author and author.pk) else None, body=body,
                                  read_by_customer_at=now if sender == "customer" else None,
                                  read_by_technician_at=now if sender == "technician" else None)
    _alert(job, m)
    return m


def _alert(job, m):
    preview = m.body if len(m.body) <= 120 else m.body[:117] + "…"
    if m.sender != JobMessage.Sender.TECHNICIAN:
        from apps.notifications.models import Notification
        from apps.notifications.services import notify_users
        user = job.professional.employee.user
        if user:
            title = f"Message from {_who(m)} ({job.reference})"
            transaction.on_commit(lambda: notify_users([user], category=Notification.Category.PROJECT, title=title,
                                                       message=preview, link=f"/dashboard/field/jobs/{job.public_id}/#chat",
                                                       push_tag=f"kp-chat-{job.pk}"))
    if m.sender != JobMessage.Sender.CUSTOMER:
        req = getattr(job, "job_request", None)
        if req and req.push_endpoint:
            from apps.notifications.services import _payload, deliver_push, push_enabled
            if push_enabled():
                from .services import job_card_token
                from django.urls import reverse
                url = reverse("network:job_card", args=[job_card_token(job)]) + "#chat"
                data = _payload(f"Message from {_who(m)}", preview, url, tag=f"kp-chat-{job.pk}")
                ep, p, a = req.push_endpoint, req.push_p256dh, req.push_auth
                transaction.on_commit(lambda: deliver_push(ep, p, a, data))
