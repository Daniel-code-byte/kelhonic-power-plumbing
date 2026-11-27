from django.core.management.base import BaseCommand

from apps.etims.services import retry_pending
from apps.security.jobs import recorded


class Command(BaseCommand):
    help = "Send KRA eTIMS invoices and credit notes that are still waiting (e.g. after a network outage)."

    def handle(self, *args, **opts):
        with recorded("etims_retry") as log:
            sent, failed = retry_pending()
            log.write(f"sent {sent}, rejected {failed}")
        self.stdout.write(f"eTIMS: sent {sent}, rejected {failed}.")
