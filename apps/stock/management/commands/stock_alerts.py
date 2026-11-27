from django.core.management.base import BaseCommand

from apps.stock.services import alert_low_stock


class Command(BaseCommand):
    help = "Tell operations about materials at or below their reorder level."

    def handle(self, *args, **opts):
        self.stdout.write(f"{alert_low_stock()} low-stock line(s).")
