"""
Run once a day (e.g. 05:30). Each step runs even if an earlier one fails.
  - maintenance plan visits, licence expiry reminders,
    fraud scan, payment reconciliation
"""
from django.core.management import call_command
from django.core.management.base import BaseCommand

from apps.security.jobs import qualification_reminders, recorded


class Command(BaseCommand):
    help = "Daily housekeeping: plan visits, licence reminders, fraud scan, reconciliation."

    def handle(self, *args, **opts):
        with recorded("daily_tasks") as log:
            steps = [
                ("maintenance plan visits", self._plans),
                ("contracts: billing and visits", self._contracts),
                ("licence reminders", qualification_reminders),
                ("fraud scan", self._fraud),
                ("reconciliation", lambda: call_command("reconcile_payments", verbosity=0)),
                ("KRA eTIMS retry", lambda: call_command("etims_retry", verbosity=0)),
                ("low-stock alerts", lambda: call_command("stock_alerts", verbosity=0)),
                ("visitor data older than 13 months removed", self._prune_visits),
            ]
            failed = []
            for name, fn in steps:
                try:
                    out = fn()
                    log.write(f"{name}: ok{'' if out is None else f' ({out})'}\n")
                except Exception as exc:  # noqa: BLE001
                    failed.append(name)
                    log.write(f"{name}: FAILED {exc}\n")
            self.stdout.write(log.getvalue())
            if failed:
                raise RuntimeError("Steps failed: " + ", ".join(failed))

    def _plans(self):
        from apps.care.services import daily_plan_visits
        r = daily_plan_visits()
        return r if isinstance(r, (int, str)) else len(r or [])

    def _prune_visits(self):
        from datetime import timedelta

        from django.utils import timezone

        from apps.visitors.models import Conversion, PageView
        cut = timezone.localdate() - timedelta(days=400)
        n = PageView.objects.filter(day__lt=cut).delete()[0] + Conversion.objects.filter(day__lt=cut).delete()[0]
        return f"{n} rows"

    def _contracts(self):
        from apps.care.contracts import run_daily
        return run_daily()

    def _fraud(self):
        from apps.security.fraud import scan
        return f"{len(scan())} new alerts"
