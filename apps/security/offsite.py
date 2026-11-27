"""Off-site backups: encrypt the nightly backup and copy it to cloud storage with rclone.

Setup (once, on the server):
  1. Install rclone (https://rclone.org/install/) and run `rclone config` to add a remote, e.g. Google Drive,
     Backblaze B2, Amazon S3, Dropbox or OneDrive.
  2. `python manage.py backup_key --generate` and put the result in .env as BACKUP_ENCRYPTION_KEY.
     Save a copy of the key in a password manager: without it the off-site backups can't be opened.
  3. Set OFFSITE_REMOTE in .env, e.g. OFFSITE_REMOTE=b2:kelhonic-backups or gdrive:Kelhonic/backups

Each night `manage.py backup_data` then encrypts the database dump and files archive (AES-256-GCM),
uploads them to OFFSITE_REMOTE/<year-month>/, checks the uploaded copies, and deletes remote copies
older than OFFSITE_KEEP_DAYS. Restore: see README "Database backups".
"""
import base64
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from django.conf import settings
from django.utils import timezone

MAGIC = b"KPBK1"          # file format marker + version
NONCE_BYTES = 12
TAG_BYTES = 16
CHUNK = 1 << 20


class OffsiteError(Exception):
    pass


def generate_key():
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


def load_key(value=None):
    raw = value if value is not None else getattr(settings, "BACKUP_ENCRYPTION_KEY", "")
    try:
        key = base64.urlsafe_b64decode((raw or "").encode())
    except (ValueError, TypeError):
        key = b""
    if len(key) != 32:
        raise OffsiteError("BACKUP_ENCRYPTION_KEY is missing or not a valid key (run: manage.py backup_key --generate).")
    return key


def encrypt_file(src, dst, key):
    """Stream-encrypt src to dst: MAGIC | nonce | ciphertext | tag. Works for files of any size."""
    nonce = os.urandom(NONCE_BYTES)
    enc = Cipher(algorithms.AES(key), modes.GCM(nonce)).encryptor()
    enc.authenticate_additional_data(MAGIC)
    with open(src, "rb") as fi, open(dst, "wb") as fo:
        fo.write(MAGIC + nonce)
        for chunk in iter(lambda: fi.read(CHUNK), b""):
            fo.write(enc.update(chunk))
        fo.write(enc.finalize())
        fo.write(enc.tag)
    os.chmod(dst, 0o600)


def decrypt_file(src, dst, key):
    """Decrypt a backup made by encrypt_file. The output appears only if the file is complete and untampered."""
    size = os.path.getsize(src)
    header = len(MAGIC) + NONCE_BYTES
    if size < header + TAG_BYTES:
        raise OffsiteError("This file is too short to be a Kelhonic encrypted backup.")
    with open(src, "rb") as fi:
        if fi.read(len(MAGIC)) != MAGIC:
            raise OffsiteError("This isn't a Kelhonic encrypted backup.")
        nonce = fi.read(NONCE_BYTES)
        fi.seek(size - TAG_BYTES)
        tag = fi.read(TAG_BYTES)
        fi.seek(header)
        dec = Cipher(algorithms.AES(key), modes.GCM(nonce, tag)).decryptor()
        dec.authenticate_additional_data(MAGIC)
        remaining = size - header - TAG_BYTES
        tmp = Path(str(dst) + ".partial")
        try:
            with open(tmp, "wb") as fo:
                while remaining:
                    chunk = fi.read(min(CHUNK, remaining))
                    remaining -= len(chunk)
                    fo.write(dec.update(chunk))
                fo.write(dec.finalize())
        except InvalidTag:
            tmp.unlink(missing_ok=True)
            raise OffsiteError("Wrong key, or the file was changed or damaged.")
        os.chmod(tmp, 0o600)
        tmp.replace(dst)


def configured():
    return bool(getattr(settings, "OFFSITE_REMOTE", ""))


def _rclone(*args, timeout=3600):
    exe = shutil.which("rclone")
    if not exe:
        raise OffsiteError("rclone isn't installed on this server (https://rclone.org/install/).")
    proc = subprocess.run([exe, *args], capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        lines = [ln for ln in (proc.stderr or proc.stdout).splitlines() if ln.strip() and "NOTICE:" not in ln]
        raise OffsiteError(" ".join(lines)[-800:] or f"rclone {args[0]} failed")
    return proc.stdout


def upload(record):
    """Encrypt and upload one BackupRecord's files. Updates the record; never raises."""
    from .backups import backup_dir
    if not configured():
        record.offsite_status = "skipped"
        record.save(update_fields=["offsite_status"])
        return record
    remote = settings.OFFSITE_REMOTE.rstrip("/")
    folder = f"{remote}/{timezone.localtime(record.started_at):%Y-%m}"
    try:
        key = load_key()
        names = [n for n in (record.database_file, record.files_archive) if n]
        with tempfile.TemporaryDirectory(prefix="kp-offsite-") as tmp:
            os.chmod(tmp, 0o700)
            for name in names:
                encrypt_file(backup_dir() / name, Path(tmp) / (name + ".enc"), key)
            sums = backup_dir() / (record.database_file.split(".")[0] + ".sha256")
            if sums.exists():
                shutil.copy(sums, Path(tmp) / sums.name)   # checksums of the unencrypted files (no customer data)
            _rclone("copy", tmp, folder, "--no-traverse")
            _rclone("check", tmp, folder, "--one-way")      # every uploaded file is there and matches
        record.offsite_status, record.offsite_error = "ok", ""
        record.offsite_at, record.offsite_location = timezone.now(), folder
    except (OffsiteError, OSError, subprocess.TimeoutExpired) as exc:
        record.offsite_status, record.offsite_error = "failed", str(exc)[:2000]
    record.save(update_fields=["offsite_status", "offsite_error", "offsite_at", "offsite_location"])
    if record.offsite_status == "ok":
        prune_remote()
    return record


def prune_remote():
    days = int(getattr(settings, "OFFSITE_KEEP_DAYS", 90))
    if days <= 0:
        return
    try:
        _rclone("delete", settings.OFFSITE_REMOTE.rstrip("/"), "--min-age", f"{days}d", "--rmdirs")
    except (OffsiteError, subprocess.TimeoutExpired):
        pass   # pruning failing is not urgent; the next night tries again
