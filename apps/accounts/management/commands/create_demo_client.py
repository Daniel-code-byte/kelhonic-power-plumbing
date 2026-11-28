"""Create a client-portal account for demonstrating the portal (safe to run on every deploy).

    DEMO_CLIENT_PASSWORD=... python manage.py create_demo_client --email demo.client@example.com \
        --password-env DEMO_CLIENT_PASSWORD

The account is a normal portal client: it signs in at /portal/login/ with the email and password and sees only
its own quotations, projects, invoices and receipts (none until staff create some for it). Delete it from the
dashboard (Clients) when the demo is over.
"""
import os

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import CustomUser
from apps.clients.models import Client
from apps.core.models import CountryConfiguration


class Command(BaseCommand):
    help = "Create a demo client-portal account if it does not exist yet."

    def add_arguments(self, parser):
        parser.add_argument("--email", required=True)
        parser.add_argument("--name", default="Demo Client")
        parser.add_argument("--phone", default="0700000000")
        parser.add_argument("--country", default="KE")
        parser.add_argument("--password-env", required=True, help="Environment variable that holds the password.")

    def handle(self, *args, **o):
        email = o["email"].strip().lower()
        if CustomUser.objects.filter(email__iexact=email).exists():
            self.stdout.write(f"Portal account {email} already exists; left unchanged.")
            return
        password = os.environ.get(o["password_env"], "")
        if not password:
            self.stdout.write(f"{o['password_env']} is not set; demo client not created.")
            return
        country = CountryConfiguration.objects.filter(code=o["country"]).first() or CountryConfiguration.objects.first()
        if not country:
            raise CommandError("No country is set up yet; run load_initial_content first.")
        user = CustomUser(username=f"client-{email}"[:150], email=email, user_type=CustomUser.UserType.CLIENT,
                          first_name=o["name"].split(" ")[0], last_name=" ".join(o["name"].split(" ")[1:]))
        try:
            password_validation.validate_password(password, user)
        except ValidationError as e:
            raise CommandError(" ".join(e.messages))
        with transaction.atomic():
            user.set_password(password)
            user.is_active = True
            user.phone, user.country = o["phone"], country
            user.save()
            client = Client.objects.filter(email__iexact=email, is_archived=False).first() or Client.objects.create(
                name=o["name"], email=email, phone=o["phone"], country=country, category=Client.Category.INDIVIDUAL,
                notes="Demo portal account created by create_demo_client.")
            client.portal_user = user
            client.save(update_fields=["portal_user", "updated_at"])
        self.stdout.write(self.style.SUCCESS(f"Demo client portal account {email} is ready (client {client.client_number})."))
