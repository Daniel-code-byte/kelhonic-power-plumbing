"""
Backups: the database (pg_dump on PostgreSQL, otherwise Django's dumpdata) and
an archive of uploaded files, written to BACKUP_DIR with a SHA-256 checksum,
keeping the newest N sets. Copy BACKUP_DIR off the server (e.g. rclone/rsync)
so a disk failure doesn't take the backups with it.
"""
import gzip
import hashlib
import io
import os
import shutil
import subprocess
import tarfile
from pathlib import Path

from django.conf import settings
from django.core.management import call_command
from django.db import connection
from django.utils import timezone

from .models import BackupRecord


def backup_dir():
    d = Path(getattr(settings, "BACKUP_DIR", settings.BASE_DIR / "backups"))
    d.mkdir(parents=True, exist_ok=True)
    try:
        os.chmod(d, 0o700)
    except OSError:
        pass
    return d


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _dump_database(target_base):
    db = connection.settings_dict   # the database the app is actually connected to
    if connection.vendor == "postgresql" and shutil.which("pg_dump"):
        out = target_base.with_suffix(".dump")
        env = dict(os.environ, PGPASSWORD=str(db.get("PASSWORD") or ""))
        cmd = ["pg_dump", "--format=custom", "--no-owner", "--file", str(out), "--host", str(db.get("HOST") or "localhost"),
               "--port", str(db.get("PORT") or 5432), "--username", str(db.get("USER") or ""), str(db["NAME"])]
        subprocess.run(cmd, check=True, env=env, capture_output=True, timeout=3600)
        return out, "pg_dump"
    out = target_base.with_suffix(".json.gz")
    buf = io.StringIO()
    call_command("dumpdata", "--natural-foreign", "--natural-primary", "--exclude=contenttypes", "--exclude=auth.permission",
                 "--exclude=sessions", "--exclude=admin.logentry", stdout=buf)
    with gzip.open(out, "wt", encoding="utf-8") as f:
        f.write(buf.getvalue())
    return out, "dumpdata"


def _archive_files(target_base):
    out = target_base.with_name(target_base.name + "-files.tar.gz")
    with tarfile.open(out, "w:gz") as tar:
        for label, root in (("media", settings.MEDIA_ROOT), ("private_media", getattr(settings, "PRIVATE_MEDIA_ROOT", ""))):
            if root and os.path.isdir(root):
                tar.add(root, arcname=label)
    return out


def run(keep=14, include_files=True):
    rec = BackupRecord.objects.create()
    stamp = timezone.localtime().strftime("%Y%m%d-%H%M%S")
    base = backup_dir() / f"kelhonic-{stamp}"
    try:
        db_file, method = _dump_database(base)
        files = _archive_files(base) if include_files else None
        for p in (db_file, files):
            if p:
                os.chmod(p, 0o600)
        rec.method, rec.database_file = method, db_file.name
        rec.files_archive = files.name if files else ""
        rec.size_bytes = db_file.stat().st_size + (files.stat().st_size if files else 0)
        rec.sha256 = _sha(db_file)
        rec.status = BackupRecord.Status.OK
        (backup_dir() / f"kelhonic-{stamp}.sha256").write_text(
            f"{rec.sha256}  {db_file.name}\n" + (f"{_sha(files)}  {files.name}\n" if files else ""))
    except Exception as exc:  # noqa: BLE001
        rec.status, rec.error = BackupRecord.Status.FAILED, str(exc)[:2000]
    rec.finished_at = timezone.now()
    rec.save()
    if rec.status == BackupRecord.Status.OK:
        rotate(keep)
    return rec


def rotate(keep):
    sets = sorted({p.name.split("-files")[0].split(".")[0] for p in backup_dir().glob("kelhonic-*")}, reverse=True)
    for old in sets[keep:]:
        for p in backup_dir().glob(old + "*"):
            try:
                p.unlink()
            except OSError:
                pass


def verify(record):
    """Re-read a backup and compare its checksum."""
    path = backup_dir() / record.database_file
    return path.exists() and _sha(path) == record.sha256
