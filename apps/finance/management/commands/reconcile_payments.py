"""Daily: re-verify unconfirmed Paystack checkouts and refunds, then alert finance to anything that doesn't add up."""
from django.core.management.base import BaseCommand

from apps.accounts.models import Role
from apps.finance import refunds
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles


class Command(BaseCommand):
    help = "Reconcile Paystack checkouts, receipts, refunds, invoices and payouts."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=60)
        parser.add_argument("--no-gateway", action="store_true", help="Skip calling Paystack")

    def handle(self, *args, days, no_gateway, **opts):
        r = {"checked": 0, "recovered": 0}
        if not no_gateway:
            try:
                r = refunds.recheck_stale_checkouts()
            except Exception as exc:  # noqa: BLE001
                self.stderr.write(f"Paystack re-check skipped: {exc}")
        items = refunds.reconciliation(days)
        bad = [i for i in items if i["severity"] == "bad"]
        if bad:
            notify_roles([Role.FINANCE], category=Notification.Category.PAYMENT,
                         title=f"Reconciliation: {len(bad)} item{'s' if len(bad) != 1 else ''} need attention",
                         message="; ".join(i["title"] for i in bad[:5]), link="/dashboard/payments/reconciliation/", email=True)
        self.stdout.write(f"Checked {r['checked']} checkouts, recovered {r['recovered']}. {len(items)} issue(s), {len(bad)} serious.")
