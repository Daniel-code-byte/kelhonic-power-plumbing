"""Everything that changes a call-back request goes through here, so rules and alerts live in one place."""
import re
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action

from . import hours
from .models import MAX_NO_ANSWER, CallAttempt, CallbackRequest

# Roles that answer call-backs (see Perm.CALL_CENTER in accounts.permissions)
DESK_ROLES = ["sales", "operations_manager"]


def normalise_phone(phone, country="KE"):
    digits = re.sub(r"\D", "", phone or "")
    if digits.startswith("0"):
        digits = {"KE": "254", "NG": "234"}.get(country, "") + digits[1:]
    return digits


def valid_phone(phone):
    digits = re.sub(r"\D", "", phone or "")
    return bool(re.fullmatch(r"\+?[\d\s()-]{9,22}", (phone or "").strip())) and 9 <= len(digits) <= 15


def danger_in(text):
    """Name of the safety emergency a customer's note mentions (sparks, burning smell, shock...), or ''."""
    if not text:
        return ""
    from apps.chatbot import engine, safety
    n = engine.norm(text)
    key = engine.emergency_topic(n, engine.toks(n))
    return safety.TOPICS[key][1] if key else ""


def default_priority(topic, message=""):
    if danger_in(message):
        return CallbackRequest.Priority.URGENT
    return CallbackRequest.Priority.HIGH if topic in ("repair", "complaint") else CallbackRequest.Priority.NORMAL


def open_duplicate(phone, country):
    """An open request from the same number in the last 24 hours, if any."""
    target = normalise_phone(phone, country)
    since = timezone.now() - timedelta(hours=24)
    for req in CallbackRequest.objects.filter(status__in=CallbackRequest.OPEN, created_at__gte=since):
        if normalise_phone(req.phone, req.country) == target:
            return req
    return None


def create_request(*, full_name, phone, country="KE", topic="other", preferred_time="asap", message="", email="",
                   location="", language="en", source="website", ip=None, created_by=None, priority=None, consent=True,
                   notify=True):
    """Create (or merge into an existing open) call-back request. Returns (request, created)."""
    dup = open_duplicate(phone, country)
    if dup:
        extra = (message or "").strip()
        if extra and extra not in dup.message:
            dup.message = (dup.message + "\n\n" if dup.message else "") + f"[{timezone.localtime():%d %b %H:%M}] {extra}"
            fields = ["message", "updated_at"]
            if danger_in(extra) and dup.priority != CallbackRequest.Priority.URGENT:
                dup.priority, dup.due_at = CallbackRequest.Priority.URGENT, min(dup.due_at, hours.due_time("urgent"))
                fields += ["priority", "due_at"]
                transaction.on_commit(lambda: alert_new(dup.pk))
            dup.save(update_fields=fields)
        return dup, False
    req = CallbackRequest.objects.create(
        full_name=full_name.strip()[:150], phone=phone.strip()[:30], email=(email or "").strip()[:254],
        country=country if country in ("KE", "NG") else "KE", location=(location or "").strip()[:120],
        topic=topic, preferred_time=preferred_time, message=(message or "").strip()[:1000], language=language,
        source=source, priority=priority or default_priority(topic, message), consent_given=consent, ip_address=ip or None,
        created_by=created_by if (created_by and created_by.pk) else None,
    )
    if notify:
        transaction.on_commit(lambda: alert_new(req.pk))
    return req, True


def alert_new(pk):
    from apps.core.models import WebsiteSetting
    from apps.core.utils import send_templated_email
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles

    req = CallbackRequest.objects.filter(pk=pk).first()
    if not req:
        return
    label = {"urgent": "URGENT call-back", "high": "Priority call-back"}.get(req.priority, "Call-back request")
    notify_roles(DESK_ROLES, category=Notification.Category.CALLBACK,
                 title=f"{label}: {req.full_name}"[:200],
                 message=f"{req.get_topic_display()} · {req.phone} · call by {timezone.localtime(req.due_at):%d %b %H:%M}",
                 link=f"/dashboard/calls/{req.public_id}/")
    site = WebsiteSetting.load()
    if req.priority in ("urgent", "high") and site.notification_email_list:
        send_templated_email(f"[{label}] {req.full_name} — {req.get_topic_display()}", "emails/callback_staff_alert.html",
                             {"req": req}, site.notification_email_list)
    if req.email:
        send_templated_email(
            f"We'll call you back — {req.reference}" if req.language != "sw" else f"Tutakupigia — {req.reference}",
            "emails/callback_received.html", {"req": req, "promise": hours.promise(req, req.language), "sw": req.language == "sw"},
            [req.email])


def take(req, user, request=None):
    req.assigned_to = user
    if req.status == CallbackRequest.Status.NEW:
        req.status = CallbackRequest.Status.ASSIGNED
    req.save(update_fields=["assigned_to", "status", "updated_at"])
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=req, details={"assigned_to": user.get_username()})


def assign(req, user, by, request=None):
    req.assigned_to = user
    if user and req.status == CallbackRequest.Status.NEW:
        req.status = CallbackRequest.Status.ASSIGNED
    req.save(update_fields=["assigned_to", "status", "updated_at"])
    log_action(AuditLog.Action.UPDATED, request=request, user=by, obj=req,
               details={"assigned_to": user.get_username() if user else None})
    if user and user != by:
        from apps.notifications.models import Notification
        from apps.notifications.services import notify_users
        notify_users([user], category=Notification.Category.CALLBACK, title=f"Call-back assigned to you: {req.full_name}"[:200],
                     message=f"{req.phone} · call by {timezone.localtime(req.due_at):%d %b %H:%M}",
                     link=f"/dashboard/calls/{req.public_id}/")


def log_attempt(req, agent, *, result, notes="", minutes=None, direction="out", call_again_at=None, request=None):
    """Record one call. Unanswered calls are retried; after MAX_NO_ANSWER the request becomes unreachable."""
    now = timezone.now()
    attempt = CallAttempt.objects.create(request=req, agent=agent, result=result, notes=notes.strip(), minutes=minutes,
                                         direction=direction)
    fields = ["updated_at"]
    if not req.first_contact_at:
        req.first_contact_at = now
        fields.append("first_contact_at")
    if not req.assigned_to_id and agent:
        req.assigned_to = agent
        fields.append("assigned_to")
    S = CallbackRequest.Status
    if result == CallAttempt.Result.WRONG_NUMBER:
        req.status, req.outcome, req.completed_at = S.UNREACHABLE, CallbackRequest.Outcome.WRONG_NUMBER, now
        fields += ["status", "outcome", "completed_at"]
    elif result in CallAttempt.NOT_REACHED:
        if req.no_answer_count >= MAX_NO_ANSWER:
            req.status, req.completed_at = S.UNREACHABLE, now
            fields += ["status", "completed_at"]
            if req.email:
                transaction.on_commit(lambda: _tell_unreachable(req.pk))
        else:
            req.status = S.SCHEDULED
            req.due_at = call_again_at or hours.add_working_minutes(now, 60)
            fields += ["status", "due_at"]
    else:  # answered
        if call_again_at:
            req.status, req.due_at = S.SCHEDULED, call_again_at
            fields += ["status", "due_at"]
        elif req.status in (S.NEW, S.SCHEDULED):
            req.status = S.ASSIGNED
            fields.append("status")
    req.save(update_fields=list(dict.fromkeys(fields)))
    log_action(AuditLog.Action.UPDATED, request=request, user=agent, obj=req,
               details={"call": result, "status": req.status})
    return attempt


def _tell_unreachable(pk):
    from apps.core.utils import send_templated_email
    req = CallbackRequest.objects.filter(pk=pk).first()
    if req and req.email:
        send_templated_email(
            "We tried to call you" if req.language != "sw" else "Tulijaribu kukupigia",
            "emails/callback_unreachable.html", {"req": req, "sw": req.language == "sw"}, [req.email])


def complete(req, by, outcome, note="", request=None):
    req.status, req.outcome, req.outcome_note, req.completed_at = CallbackRequest.Status.COMPLETED, outcome, note.strip(), timezone.now()
    if not req.assigned_to_id:
        req.assigned_to = by
    req.save(update_fields=["status", "outcome", "outcome_note", "completed_at", "assigned_to", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=by, obj=req, details={"status": "completed", "outcome": outcome})


def cancel(req, by, note="", request=None):
    req.status, req.outcome_note, req.completed_at = CallbackRequest.Status.CANCELLED, note.strip(), timezone.now()
    req.save(update_fields=["status", "outcome_note", "completed_at", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=by, obj=req, details={"status": "cancelled"})


def reopen(req, by, request=None):
    req.status = CallbackRequest.Status.ASSIGNED if req.assigned_to_id else CallbackRequest.Status.NEW
    req.completed_at, req.due_at = None, hours.add_working_minutes(timezone.now(), 30)
    req.save(update_fields=["status", "completed_at", "due_at", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=by, obj=req, details={"status": "reopened"})


def schedule(req, by, when, request=None):
    req.status, req.due_at = CallbackRequest.Status.SCHEDULED, when
    req.save(update_fields=["status", "due_at", "updated_at"])
    log_action(AuditLog.Action.UPDATED, request=request, user=by, obj=req, details={"call_again_at": when.isoformat()})


def set_priority(req, by, priority, request=None):
    req.priority = priority
    if priority in ("urgent", "high") and req.is_open:
        req.due_at = min(req.due_at, hours.due_time(priority, "asap"))
    req.save(update_fields=["priority", "due_at", "updated_at"])
    log_action(AuditLog.Action.UPDATED, request=request, user=by, obj=req, details={"priority": priority})


def overdue_queryset():
    return CallbackRequest.objects.filter(status__in=CallbackRequest.OPEN, due_at__lt=timezone.now())


def send_overdue_reminders():
    """Remind the desk about overdue call-backs (run every 15 minutes during working hours)."""
    from django.core.cache import cache
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles, notify_users

    sent = 0
    if not hours.is_open():
        return sent
    for req in overdue_queryset().select_related("assigned_to"):
        if not cache.add(f"callback-overdue:{req.pk}", 1, 60 * 60):
            continue  # at most one reminder per request per hour
        mins = int((timezone.now() - req.due_at).total_seconds() // 60)
        title = f"Overdue call-back ({mins} min): {req.full_name}"[:200]
        link = f"/dashboard/calls/{req.public_id}/"
        if req.assigned_to and req.assigned_to.is_active:
            notify_users([req.assigned_to], category=Notification.Category.CALLBACK, title=title, message=req.phone, link=link)
        else:
            notify_roles(DESK_ROLES, category=Notification.Category.CALLBACK, title=title, message=req.phone, link=link)
        sent += 1
    return sent
