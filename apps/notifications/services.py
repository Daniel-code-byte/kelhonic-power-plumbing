"""
Notification fan-out: in-dashboard notifications, optional email and
optional web push (when VAPID keys are configured).
"""
import json
import logging

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Role

from .models import Notification, PushSubscription

logger = logging.getLogger(__name__)


def _recipients_for_roles(role_codes):
    User = get_user_model()
    codes = set(role_codes) | {Role.SUPER_ADMIN}
    return User.objects.filter(is_active=True).filter(
        Q(is_superuser=True) | Q(user_type=User.UserType.STAFF, role__code__in=codes)
    ).distinct()


def notify_users(users, *, category, title, message="", link="", email=False, push=True, push_tag=None, urgent=False, ttl=3600):
    users = [u for u in users if u and u.is_active]
    Notification.objects.bulk_create(
        [Notification(recipient=u, category=category, title=title[:200], message=message, link=link) for u in users]
    )
    if email:
        from apps.core.utils import send_templated_email

        addresses = sorted({u.email for u in users if u.email})
        if addresses:
            send_templated_email(title[:150], "emails/notification.html",
                                 {"title": title, "message": message, "link": link}, addresses)
    if push:
        send_push(users, title=title, body=message, url=link or "/dashboard/notifications/", tag=push_tag, urgent=urgent, ttl=ttl)
    return users


def notify_roles(role_codes, *, category, title, message="", link="", email=False):
    return notify_users(list(_recipients_for_roles(role_codes)), category=category, title=title,
                        message=message, link=link, email=email)


def push_enabled():
    return bool(getattr(settings, "VAPID_PRIVATE_KEY", "") and getattr(settings, "VAPID_PUBLIC_KEY", ""))


def _payload(title, body, url, tag=None, urgent=False):
    data = {"title": title[:120], "body": body[:240], "url": url}
    if tag:
        data["tag"] = tag[:60]
    if urgent:
        data["urgent"] = True   # service worker keeps it on screen and vibrates
    return json.dumps(data)


def deliver_push(endpoint, p256dh, auth, payload, *, urgent=False, ttl=3600):
    """Send one web push. Returns "sent", "gone" (subscription no longer valid) or "failed"."""
    try:
        from pywebpush import WebPushException, webpush
    except ImportError:  # pragma: no cover
        return "failed"
    try:
        webpush(
            subscription_info={"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}},
            data=payload,
            vapid_private_key=settings.VAPID_PRIVATE_KEY,
            vapid_claims={"sub": f"mailto:{settings.VAPID_CONTACT_EMAIL}"},
            ttl=ttl, headers={"Urgency": "high" if urgent else "normal"},
            timeout=10,
        )
        return "sent"
    except WebPushException as exc:
        status = getattr(getattr(exc, "response", None), "status_code", None)
        if status in (404, 410):  # subscription expired / revoked
            return "gone"
        logger.warning("Web push failed: %s", exc)
    except Exception:  # noqa: BLE001
        logger.exception("Web push error")
    return "failed"


def send_push(users, *, title, body="", url="/", tag=None, urgent=False, ttl=3600):
    """Deliver a web push to every registered device of the users. Silently skipped if not configured."""
    if not push_enabled() or not users:
        return 0
    sent = 0
    payload = _payload(title, body, url, tag, urgent)
    for sub in PushSubscription.objects.filter(user__in=users):
        result = deliver_push(sub.endpoint, sub.p256dh, sub.auth, payload, urgent=urgent, ttl=ttl)
        if result == "sent":
            sub.last_used_at = timezone.now()
            sub.save(update_fields=["last_used_at"])
            sent += 1
        elif result == "gone":
            sub.delete()
    return sent
