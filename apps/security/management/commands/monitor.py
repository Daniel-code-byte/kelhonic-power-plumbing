"""Health watch for cron, every 15 minutes:

    */15 * * * * cd /var/www/kelhonic/app && venv/bin/python manage.py monitor --quiet

Emails the owner (ALERT_EMAILS) when something needs attention: database or cache down, disk nearly full,
backups missing or failing, the off-site copy overdue, the daily tasks not running, or unapplied migrations.
Each problem is emailed at most once every 6 hours. Prints a summary; exits 1 if there are problems.
The site being completely unreachable is caught from outside by UptimeRobot (see README).
"""
from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.security import monitoring
from apps.security.alerts import send_alert


class Command(BaseCommand):
    help = "Check health, backups, disk and scheduled jobs; email the owner about problems."

    def add_arguments(self, parser):
        parser.add_argument("--quiet", action="store_true", help="Print only problems.")

    def handle(self, *args, quiet=False, **opts):
        problems, notes = self.checks()
        for key, subject, lines in problems:
            send_alert(f"monitor:{key}", subject, lines, throttle=timedelta(hours=6))
            self.stdout.write(self.style.ERROR(f"PROBLEM  {subject}"))
        if not quiet:
            for n in notes:
                self.stdout.write(f"ok       {n}")
        if problems:
            raise SystemExit(1)

    def checks(self):
        from apps.security.models import BackupRecord, JobRun
        problems, notes = [], []
        now = timezone.now()

        ok, parts = monitoring.health()
        if ok:
            notes.append("database and cache respond")
            try:   # customer requests nobody is watching move on to the next technicians
                from apps.network.dispatch import advance_all
                n = advance_all()
                if n:
                    notes.append(f"{n} customer request(s) moved along")
            except Exception:  # noqa: BLE001 - the health check must still run
                pass
        else:
            bad = ", ".join(k for k, v in parts.items() if v != "ok")
            problems.append(("health", f"Website health check failing: {bad}", [f"These parts aren't responding: {bad}."]))

        d = monitoring.disk(settings.BASE_DIR)
        if d and (d["used_pct"] >= 90 or d["free_gb"] < 2):
            problems.append(("disk", f"Server disk almost full ({d['used_pct']}% used)",
                             [f"Only {d['free_gb']} GB free. Backups and uploads will start failing when it's full."]))
        elif d:
            notes.append(f"disk {d['used_pct']}% used, {d['free_gb']} GB free")

        max_age = timedelta(hours=getattr(settings, "BACKUP_MAX_AGE_HOURS", 36))
        last = BackupRecord.objects.order_by("-started_at").first()
        last_ok = BackupRecord.objects.filter(status=BackupRecord.Status.OK).order_by("-started_at").first()
        if getattr(settings, "BACKUPS_MANAGED_BY_HOST", False):
            notes.append("database backups handled by the host")
        elif last is None:
            problems.append(("backup-none", "No backup has ever run",
                             ["Schedule deploy/backup.sh nightly with cron (see README)."]))
        elif last_ok is None or now - last_ok.started_at > max_age:
            when = timezone.localtime(last_ok.started_at).strftime("%d %b %H:%M") if last_ok else "never"
            reason = f" The last attempt failed: {last.error[:300]}" if last.status == BackupRecord.Status.FAILED else ""
            problems.append(("backup-old", "Backups have stopped", [f"The last successful backup was {when}.{reason}"]))
        else:
            notes.append(f"last backup {timezone.localtime(last_ok.started_at):%d %b %H:%M}")

        if getattr(settings, "OFFSITE_REMOTE", ""):
            last_off = BackupRecord.objects.filter(offsite_status="ok").order_by("-started_at").first()
            if last_off is None or now - (last_off.offsite_at or last_off.started_at) > max_age:
                when = timezone.localtime(last_off.offsite_at).strftime("%d %b %H:%M") if last_off and last_off.offsite_at else "never"
                failed = BackupRecord.objects.filter(offsite_status="failed").order_by("-started_at").first()
                why = f" Last error: {failed.offsite_error[:300]}" if failed else ""
                problems.append(("offsite-old", "Off-site backup copy is overdue",
                                 [f"The last encrypted copy reached cloud storage {when}.{why}"]))
            else:
                notes.append(f"last off-site copy {timezone.localtime(last_off.offsite_at):%d %b %H:%M}")

        run = JobRun.objects.filter(name="daily_tasks").order_by("-started_at").first()
        if run is None or now - run.started_at > timedelta(hours=36):
            problems.append(("daily-missing", "Daily tasks aren't running",
                             ["Contract billing, eTIMS retries, reminders and fraud checks run from the daily cron job, "
                              "and it hasn't run in over 36 hours."]))
        elif not run.ok and run.finished_at:
            problems.append(("daily-failed", "Daily tasks had failures", [run.output[-600:] or "See the system page."]))
        else:
            notes.append(f"daily tasks ran {timezone.localtime(run.started_at):%d %b %H:%M}")

        pending = monitoring.pending_migrations()
        if pending:
            problems.append(("migrations", f"{pending} database update(s) not applied",
                             ["Run `python manage.py migrate` on the server."]))
        return problems, notes
