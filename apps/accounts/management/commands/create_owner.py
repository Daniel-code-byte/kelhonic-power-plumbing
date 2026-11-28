"""Create (or update) the single platform-owner account.

The owner is the only account that can open the Django admin (back office). By default the
command also removes superuser rights from every other account, so the owner stays the only one.

    python manage.py create_owner --username daniel --email you@example.com
    python manage.py create_owner --list          # show who currently has owner/superuser rights

On a host without a terminal (Render's first deploy), pass the password through an environment variable:

    OWNER_PASSWORD=... python manage.py create_owner --username daniel --email you@example.com \
        --password-env OWNER_PASSWORD --if-missing
"""
import getpass
import os

from django.contrib.auth import password_validation
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.accounts.models import CustomUser, Role


class Command(BaseCommand):
    help = "Create or update the platform owner (the only account allowed into the Django admin)."

    def add_arguments(self, parser):
        parser.add_argument("--username")
        parser.add_argument("--email")
        parser.add_argument("--first-name", default="")
        parser.add_argument("--last-name", default="")
        parser.add_argument("--keep-other-superusers", action="store_true",
                            help="Do not remove superuser rights from other accounts.")
        parser.add_argument("--list", action="store_true", help="List accounts with superuser rights and exit.")
        parser.add_argument("--password-env", help="Read the password from this environment variable instead of asking.")
        parser.add_argument("--if-missing", action="store_true",
                            help="Do nothing if this account already exists (safe to run on every deploy).")

    def handle(self, *args, **o):
        if o["list"]:
            supers = CustomUser.objects.filter(is_superuser=True)
            if not supers:
                self.stdout.write("No superuser accounts.")
            for u in supers:
                self.stdout.write(f"- {u.username} <{u.email}> active={u.is_active}")
            return
        if not o["username"] or not o["email"]:
            raise CommandError("--username and --email are required.")

        if o["if_missing"] and CustomUser.objects.filter(username=o["username"]).exists():
            self.stdout.write(f"Owner account '{o['username']}' already exists; left unchanged.")
            return
        if o["password_env"]:
            password = os.environ.get(o["password_env"], "")
            if not password:
                if o["if_missing"]:
                    self.stdout.write(f"{o['password_env']} is not set; owner account not created.")
                    return
                raise CommandError(f"Environment variable {o['password_env']} is empty.")
        else:
            password = getpass.getpass("Owner password: ")
            if password != getpass.getpass("Repeat password: "):
                raise CommandError("Passwords do not match.")
        user = CustomUser.objects.filter(username=o["username"]).first() or CustomUser(username=o["username"])
        user.email = o["email"]
        try:
            password_validation.validate_password(password, user)
        except ValidationError as e:
            raise CommandError(" ".join(e.messages))

        with transaction.atomic():
            user.first_name = o["first_name"] or user.first_name
            user.last_name = o["last_name"] or user.last_name
            user.is_active = user.is_staff = user.is_superuser = True
            user.role = Role.objects.filter(code=Role.SUPER_ADMIN).first()
            if hasattr(user, "must_change_password"):
                user.must_change_password = False
            user.set_password(password)
            user.save()
            revoked = []
            if not o["keep_other_superusers"]:
                others = CustomUser.objects.filter(is_superuser=True).exclude(pk=user.pk)
                revoked = list(others.values_list("username", flat=True))
                others.update(is_superuser=False)

        self.stdout.write(self.style.SUCCESS(f"Owner account '{user.username}' is ready. Only it can open the Django admin."))
        if revoked:
            self.stdout.write(self.style.WARNING("Superuser rights removed from: " + ", ".join(revoked)))
