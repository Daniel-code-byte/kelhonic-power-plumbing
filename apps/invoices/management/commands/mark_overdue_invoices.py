"""Flag unpaid invoices past their due date. Schedule daily via cron:
    5 0 * * * cd /var/www/kelhonic/app && venv/bin/python manage.py mark_overdue_invoices
"""
from django.core.management.base import BaseCommand

from apps.invoices.services import mark_overdue


class Command(BaseCommand):
    help = "Mark issued/partially-paid invoices past their due date as Overdue."

    def handle(self, *args, **options):
        n = mark_overdue()
        self.stdout.write(self.style.SUCCESS(f"{n} invoice(s) marked overdue."))
