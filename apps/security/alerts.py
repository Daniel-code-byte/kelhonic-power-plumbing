"""Email alerts for the owner: error spikes, new kinds of error, and problems found by `manage.py monitor`.

Recipients: ALERT_EMAILS in .env (comma separated), otherwise every active owner (superuser) account.
Each kind of alert is sent at most once per throttle period so a bad night doesn't flood the inbox.
Uptime (site completely down) is watched from outside by UptimeRobot on /healthz/ — see README.
"""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.mail import send_mail
from django.utils import timezone

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 600  # error spike window: 10 minutes


def recipients():
    emails = [e for e in getattr(settings, "ALERT_EMAILS", []) if e]
    if emails:
        return emails
    from django.contrib.auth import get_user_model
    return list(get_user_model().objects.filter(is_superuser=True, is_active=True).exclude(email="")
                .values_list("email", flat=True))


def send_alert(key, subject, lines, throttle=timedelta(minutes=30)):
    """Email (and notify in the dashboard) once per `throttle` for the same key. Never raises."""
    try:
        if not cache.add(f"kp-alert:{key}", 1, int(throttle.total_seconds())):
            return False
        site = getattr(settings, "SITE_URL", "").rstrip("/")
        body = "\n".join(lines + ["", f"System status: {site}/dashboard/system/",
                                  f"Sent {timezone.localtime():%d %b %Y %H:%M} by the Kelhonic website."])
        to = recipients()
        if to:   # without EMAIL_HOST the console backend writes the alert to the server log instead
            send_mail(f"[Kelhonic alert] {subject}", body, None, to, fail_silently=True)
        try:
            from apps.accounts.models import Role
            from apps.notifications.models import Notification
            from apps.notifications.services import notify_roles
            notify_roles([Role.SUPER_ADMIN], category=Notification.Category.SYSTEM, title=subject,
                         message=lines[0] if lines else "", link="/dashboard/system/")
        except Exception:  # noqa: BLE001 - the email is what matters
            pass
        return True
    except Exception:  # noqa: BLE001 - alerting must never break the request that triggered it
        logger.exception("Could not send alert %s", key)
        return False


def note_error(fingerprint, is_new, exception, location, path):
    """Called for every unhandled server error (see monitoring.capture_exception)."""
    try:
        bucket = int(timezone.now().timestamp()) // WINDOW_SECONDS
        key = f"kp-errors:{bucket}"
        cache.add(key, 0, WINDOW_SECONDS * 2)
        try:
            count = cache.incr(key)
        except ValueError:
            cache.set(key, 1, WINDOW_SECONDS * 2)
            count = 1
        threshold = getattr(settings, "ERROR_ALERT_THRESHOLD", 10)
        if count >= threshold:
            send_alert("error-spike", f"{count} server errors in the last 10 minutes",
                       [f"The website has had {count} server errors in about 10 minutes.",
                        f"Latest: {exception} at {location or 'unknown place'} (page {path or '-'}).",
                        "Visitors may be seeing error pages. Check the error list on the system page."],
                       throttle=timedelta(minutes=30))
        elif is_new:
            send_alert(f"error-new:{fingerprint}", f"New error: {exception}",
                       [f"A new kind of error just happened: {exception}",
                        f"Where: {location or 'unknown'}", f"Page: {path or '-'}",
                        "It's listed on the system page until marked resolved."],
                       throttle=timedelta(hours=6))
    except Exception:  # noqa: BLE001
        logger.exception("Could not evaluate error alert")
