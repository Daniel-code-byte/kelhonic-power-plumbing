"""Helpers for scheduled commands: record each run so the status page can show cron is alive."""
import io
import traceback
from contextlib import contextmanager
from datetime import timedelta

from django.utils import timezone

from .models import JobRun


@contextmanager
def recorded(name):
    run = JobRun.objects.create(name=name)
    log = io.StringIO()
    try:
        yield log
        run.ok = True
    except Exception:
        log.write("\n" + traceback.format_exc()[-3000:])
        raise
    finally:
        run.finished_at, run.output = timezone.now(), log.getvalue()[-5000:]
        run.save()
        JobRun.objects.filter(name=name, started_at__lt=timezone.now() - timedelta(days=60)).delete()


def qualification_reminders():
    """Tell technicians and the office about licences that expire within 30 days, once a week each."""
    from datetime import timedelta

    from apps.accounts.models import Role
    from apps.network.models import Qualification
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles, notify_users
    today = timezone.localdate()
    if today.weekday() != 0:  # Mondays
        return 0
    soon = Qualification.objects.filter(status="verified", expires_on__gte=today, expires_on__lte=today + timedelta(days=30)) \
        .select_related("professional", "professional__employee__user")
    n = 0
    for q in soon:
        pro = q.professional
        msg = f"{q.title} expires on {q.expires_on:%d %b %Y}. Upload the renewed certificate on your profile."
        u = getattr(getattr(pro, "employee", None), "user", None)
        if u:
            notify_users([u], category=Notification.Category.SYSTEM, title="Your licence expires soon", message=msg,
                         link="/dashboard/field/profile/", email=True)
        notify_roles([Role.OPERATIONS_MANAGER], category=Notification.Category.SYSTEM,
                     title=f"{pro.display_name}: licence expires {q.expires_on:%d %b}", message=q.title,
                     link=f"/dashboard/network/technicians/{pro.public_id}/verification/")
        n += 1
    return n
