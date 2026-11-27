"""Data-subject requests (see, correct, delete, object) and email opt-outs."""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone


class EmailOptOut(models.Model):
    """Someone who asked not to get non-essential emails (review and Google review requests).

    Invoices, receipts, quotations and job updates are part of the service and are still sent."""

    email = models.EmailField(unique=True)
    source = models.CharField(max_length=20, default="link")   # link | one-click | staff
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.email = (self.email or "").strip().lower()
        super().save(*args, **kwargs)

    def __str__(self):
        return self.email


class DataRequest(models.Model):
    class Kind(models.TextChoices):
        ACCESS = "access", "See a copy of my data"
        CORRECTION = "correction", "Correct my data"
        DELETION = "deletion", "Delete my data"
        OBJECTION = "objection", "Stop or limit how my data is used"

    class Status(models.TextChoices):
        UNVERIFIED = "unverified", "Waiting for email confirmation"
        OPEN = "open", "Open"
        IN_PROGRESS = "in_progress", "In progress"
        DONE = "done", "Completed"
        DECLINED = "declined", "Declined (with reasons)"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=30, unique=True)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    full_name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30, blank=True)
    details = models.TextField(blank=True, help_text="What the request is about, e.g. which details are wrong.")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.UNVERIFIED, db_index=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    due_on = models.DateField(null=True, blank=True, db_index=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    outcome = models.TextField(blank=True, help_text="What was done. Sent to the person when the request is closed.")
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                                   related_name="data_requests_handled")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["due_on", "-created_at"]

    def __str__(self):
        return f"{self.reference} {self.get_kind_display()}"

    @property
    def is_overdue(self):
        return self.status in (self.Status.OPEN, self.Status.IN_PROGRESS) and self.due_on and self.due_on < timezone.localdate()

    @property
    def days_left(self):
        return (self.due_on - timezone.localdate()).days if self.due_on else None
