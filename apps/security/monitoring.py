"""Error capture, health checks and the figures for the system status page."""
import hashlib
import logging
import os
import shutil
import traceback
from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.db.models import F
from django.utils import timezone

logger = logging.getLogger(__name__)


def capture_exception(sender, request=None, **kwargs):
    """Group unhandled server errors by exception type and place raised. Never stores request data."""
    import sys
    exc_type, exc, tb = sys.exc_info()
    if exc_type is None:
        return
    try:
        from .models import ErrorEvent
        frames = traceback.extract_tb(tb)
        app_frames = [f for f in frames if str(settings.BASE_DIR) in f.filename and "site-packages" not in f.filename] or frames
        last = app_frames[-1] if app_frames else None
        loc = f"{os.path.relpath(last.filename, settings.BASE_DIR)}:{last.lineno} in {last.name}" if last else ""
        path = (request.path if request is not None else "")[:300]
        fp = hashlib.sha256(f"{exc_type.__name__}|{loc}".encode()).hexdigest()
        updated = ErrorEvent.objects.filter(fingerprint=fp).update(count=F("count") + 1, last_seen=timezone.now(), path=path,
                                                                  message=str(exc)[:500], is_resolved=False)
        if not updated:
            ErrorEvent.objects.create(fingerprint=fp, exception=exc_type.__name__[:120], message=str(exc)[:500], path=path,
                                      method=(getattr(request, "method", "") or "")[:8], location=loc[:300])
        from .alerts import note_error
        note_error(fp, not updated, exc_type.__name__, loc, path)
    except Exception:  # noqa: BLE001  error capture must never raise
        logger.exception("Could not record error event")


def health():
    """Cheap checks for an uptime monitor. Returns (ok, checks)."""
    checks = {}
    try:
        with connection.cursor() as c:
            c.execute("SELECT 1")
        checks["database"] = "ok"
    except Exception:  # noqa: BLE001
        checks["database"] = "error"
    try:
        from django.core.cache import cache
        cache.set("kp-health", "1", 10)
        checks["cache"] = "ok" if cache.get("kp-health") == "1" else "error"
    except Exception:  # noqa: BLE001
        checks["cache"] = "error"
    return all(v == "ok" for v in checks.values()), checks


def pending_migrations():
    try:
        from django.db.migrations.executor import MigrationExecutor
        ex = MigrationExecutor(connection)
        return len(ex.migration_plan(ex.loader.graph.leaf_nodes()))
    except Exception:  # noqa: BLE001
        return None


def disk(path):
    try:
        u = shutil.disk_usage(path)
        return {"free_gb": round(u.free / 1e9, 1), "used_pct": round(u.used * 100 / u.total)}
    except OSError:
        return None


def folder_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def status():
    from apps.accounts.models import CustomUser
    from apps.audit.models import AuditLog

    from .models import BackupRecord, ErrorEvent, FraudFlag, JobRun, StaffTOTP
    ok, checks = health()
    now = timezone.now()
    last_backup = BackupRecord.objects.filter(status=BackupRecord.Status.OK).first()
    staff = CustomUser.objects.filter(is_active=True, user_type=CustomUser.UserType.STAFF)
    with_2fa = StaffTOTP.objects.filter(user__in=staff, confirmed_at__isnull=False).count()
    jobs = {}
    for name in ("daily_tasks", "backup_data"):
        r = JobRun.objects.filter(name=name).first()
        jobs[name] = r
    warnings = []
    if getattr(settings, "OFFSITE_REMOTE", ""):
        last_off = BackupRecord.objects.filter(offsite_status="ok").first()
        if not last_off or now - (last_off.offsite_at or last_off.started_at) > timedelta(hours=36):
            warnings.append("No off-site backup copy in the last 36 hours.")
    if not last_backup:
        warnings.append("No successful backup recorded yet. Schedule `python manage.py backup_data` daily.")
    elif now - last_backup.started_at > timedelta(hours=36):
        warnings.append(f"Last successful backup was {(now - last_backup.started_at).days} day(s) ago.")
    if jobs["daily_tasks"] is None or now - jobs["daily_tasks"].started_at > timedelta(hours=36):
        warnings.append("The daily tasks job hasn't run in the last 36 hours. Check the cron schedule.")
    pm = pending_migrations()
    if pm:
        warnings.append(f"{pm} database migration(s) not applied. Run `python manage.py migrate`.")
    if settings.DEBUG:
        warnings.append("DEBUG is on. It must be off in production.")
    d = disk(settings.MEDIA_ROOT if os.path.isdir(settings.MEDIA_ROOT) else settings.BASE_DIR)
    if d and d["used_pct"] >= 90:
        warnings.append(f"Disk is {d['used_pct']}% full.")
    return {
        "ok": ok, "checks": checks, "warnings": warnings, "pending_migrations": pm, "disk": d,
        "offsite_configured": bool(getattr(settings, "OFFSITE_REMOTE", "")),
        "db_engine": connection.vendor, "debug": settings.DEBUG,
        "last_backup": last_backup, "backups": BackupRecord.objects.all()[:8],
        "errors": ErrorEvent.objects.filter(is_resolved=False)[:15], "errors_24h": ErrorEvent.objects.filter(last_seen__gte=now - timedelta(hours=24)).count(),
        "flags_open": FraudFlag.objects.filter(status__in=["open_flag", "investigating"]).count(),
        "failed_logins_24h": AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED, timestamp__gte=now - timedelta(hours=24)).count(),
        "lockouts_24h": AuditLog.objects.filter(action=AuditLog.Action.LOCKOUT, timestamp__gte=now - timedelta(hours=24)).count(),
        "staff_total": staff.count(), "staff_2fa": with_2fa, "jobs": jobs,
        "staff_without_2fa": staff.exclude(totp__confirmed_at__isnull=False).select_related("role").order_by("username")[:30],
    }
