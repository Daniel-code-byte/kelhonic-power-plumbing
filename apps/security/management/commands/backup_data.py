from django.core.management.base import BaseCommand, CommandError

from apps.security import backups
from apps.security.jobs import recorded


class Command(BaseCommand):
    help = "Back up the database and uploaded files to BACKUP_DIR, keeping the newest N sets."

    def add_arguments(self, parser):
        parser.add_argument("--keep", type=int, default=14)
        parser.add_argument("--no-files", action="store_true", help="Database only")

    def handle(self, *args, keep, no_files, **opts):
        with recorded("backup_data") as log:
            rec = backups.run(keep=keep, include_files=not no_files)
            log.write(f"{rec.status} {rec.method} {rec.database_file} {rec.size_bytes} bytes\n{rec.error}")
            if rec.status == "ok":
                from apps.security import offsite
                offsite.upload(rec)
                log.write(f"\noff-site: {rec.offsite_status} {rec.offsite_location} {rec.offsite_error}")
                if rec.offsite_status == "failed":
                    from apps.security.alerts import send_alert
                    send_alert("offsite-failed", "Off-site backup failed",
                               ["Tonight's backup was made on the server but could NOT be copied off-site.",
                                f"Reason: {rec.offsite_error[:400]}"])
            if rec.status != "ok":
                from apps.accounts.models import Role
                from apps.notifications.models import Notification
                from apps.notifications.services import notify_roles
                notify_roles([Role.SUPER_ADMIN], category=Notification.Category.SYSTEM, title="Backup failed",
                             message=rec.error[:300], link="/dashboard/system/", email=True)
                raise CommandError(f"Backup failed: {rec.error}")
        self.stdout.write(f"Backup written: {rec.database_file} ({rec.size_bytes / 1e6:.1f} MB), sha256 {rec.sha256[:12]}…")
        if rec.offsite_status == "ok":
            self.stdout.write(f"Encrypted copy uploaded to {rec.offsite_location}")
        elif rec.offsite_status == "failed":
            self.stderr.write(f"Off-site copy FAILED: {rec.offsite_error}")
        else:
            self.stdout.write("Off-site copy skipped (OFFSITE_REMOTE isn't set).")
