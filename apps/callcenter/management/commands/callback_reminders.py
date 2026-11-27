"""Remind the call desk about overdue call-backs. Schedule every 15 minutes, e.g. cron: */15 * * * *"""
from django.core.management.base import BaseCommand

from apps.callcenter.services import send_overdue_reminders


class Command(BaseCommand):
    help = "Send reminders for overdue call-back requests (only during call-center hours)."

    def handle(self, *args, **options):
        n = send_overdue_reminders()
        self.stdout.write(f"Sent {n} overdue call-back reminder(s).")
