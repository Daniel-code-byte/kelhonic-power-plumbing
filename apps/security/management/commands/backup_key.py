"""Create the key that encrypts off-site backups, or decrypt a downloaded backup.

    python manage.py backup_key --generate                       # prints a new key for .env
    python manage.py backup_key --decrypt kelhonic-….dump.enc     # writes kelhonic-….dump next to it
"""
from pathlib import Path

from django.core.management.base import BaseCommand, CommandError

from apps.security import offsite


class Command(BaseCommand):
    help = "Generate the off-site backup encryption key, or decrypt a downloaded backup file."

    def add_arguments(self, parser):
        parser.add_argument("--generate", action="store_true", help="Print a new random key.")
        parser.add_argument("--decrypt", metavar="FILE", help="Decrypt a .enc backup file.")
        parser.add_argument("--key", help="Key to use for --decrypt (default: BACKUP_ENCRYPTION_KEY from .env).")

    def handle(self, *args, generate=False, decrypt=None, key=None, **opts):
        if generate:
            self.stdout.write(offsite.generate_key())
            self.stderr.write("Put this in .env as BACKUP_ENCRYPTION_KEY=… and save a copy in your password manager. "
                              "Without it the off-site backups can't be opened.")
            return
        if decrypt:
            src = Path(decrypt)
            if not src.exists():
                raise CommandError(f"{src} doesn't exist.")
            dst = src.with_suffix("") if src.suffix == ".enc" else src.with_name(src.name + ".decrypted")
            try:
                offsite.decrypt_file(src, dst, offsite.load_key(key))
            except offsite.OffsiteError as exc:
                raise CommandError(str(exc))
            self.stdout.write(f"Decrypted to {dst}")
            return
        raise CommandError("Use --generate or --decrypt FILE.")
