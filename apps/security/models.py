"""Fraud flags, two-step sign-in, backups, error events and scheduled-job runs."""
from django.conf import settings
from django.db import models


class FraudFlag(models.Model):
    class Severity(models.TextChoices):
        HIGH = "high", "High"
        MEDIUM = "medium", "Medium"
        LOW = "low", "Low"

    class Status(models.TextChoices):
        OPEN = "open_flag", "Open"
        INVESTIGATING = "investigating", "Investigating"
        RESOLVED = "resolved", "Resolved"
        DISMISSED = "dismissed", "Not a problem"

    rule = models.CharField(max_length=40, db_index=True)
    fingerprint = models.CharField(max_length=120, unique=True, help_text="Stops the same finding being raised twice")
    severity = models.CharField(max_length=8, choices=Severity.choices, default=Severity.MEDIUM, db_index=True)
    title = models.CharField(max_length=200)
    detail = models.TextField(blank=True)
    link = models.CharField(max_length=300, blank=True)
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.OPEN, db_index=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["status", "-created_at"]

    def __str__(self):
        return self.title

    @property
    def is_open(self):
        return self.status in (self.Status.OPEN, self.Status.INVESTIGATING)


class StaffTOTP(models.Model):
    """Authenticator-app second step for a staff account. The secret is stored encrypted."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="totp")
    secret_encrypted = models.TextField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_step = models.BigIntegerField(default=0, help_text="Last time-step used, so a code can't be replayed")
    recovery_hashes = models.JSONField(default=list, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"2-step sign-in for {self.user}"

    @property
    def is_active(self):
        return bool(self.confirmed_at)


class BackupRecord(models.Model):
    class Status(models.TextChoices):
        OK = "ok", "Completed"
        FAILED = "failed", "Failed"
        RUNNING = "running", "Running"

    started_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.RUNNING)
    method = models.CharField(max_length=20, blank=True, help_text="pg_dump or dumpdata")
    database_file = models.CharField(max_length=300, blank=True)
    files_archive = models.CharField(max_length=300, blank=True)
    size_bytes = models.BigIntegerField(default=0)
    sha256 = models.CharField(max_length=64, blank=True)
    error = models.TextField(blank=True)
    offsite_status = models.CharField(max_length=10, blank=True, help_text="ok, failed or skipped")
    offsite_at = models.DateTimeField(null=True, blank=True)
    offsite_location = models.CharField(max_length=300, blank=True)
    offsite_error = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at"]


class ErrorEvent(models.Model):
    """Server errors grouped by where they happen. Holds no request bodies or secrets."""
    fingerprint = models.CharField(max_length=64, unique=True)
    exception = models.CharField(max_length=120)
    message = models.CharField(max_length=500, blank=True)
    path = models.CharField(max_length=300)
    method = models.CharField(max_length=8, blank=True)
    location = models.CharField(max_length=300, blank=True, help_text="File and line where it was raised")
    count = models.PositiveIntegerField(default=1)
    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField(auto_now=True, db_index=True)
    is_resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ["is_resolved", "-last_seen"]


class JobRun(models.Model):
    """One run of a scheduled command, so the status page shows whether cron is working."""
    name = models.CharField(max_length=60, db_index=True)
    started_at = models.DateTimeField(auto_now_add=True, db_index=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    ok = models.BooleanField(default=False)
    output = models.TextField(blank=True)

    class Meta:
        ordering = ["-started_at"]
