from django.conf import settings
from django.db import models

from apps.core.models import TimeStampedModel


class Notification(TimeStampedModel):
    class Category(models.TextChoices):
        ENQUIRY = "enquiry", "New enquiry"
        QUOTATION = "quotation", "Quotation"
        PROJECT = "project", "Project"
        INVOICE = "invoice", "Invoice"
        PAYMENT = "payment", "Payment"
        APPLICATION = "application", "Job application"
        CONTACT = "contact", "Contact message"
        CALLBACK = "callback", "Call-back request"
        SYSTEM = "system", "System"

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="notifications")
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.SYSTEM)
    title = models.CharField(max_length=200)
    message = models.TextField(blank=True)
    link = models.CharField(max_length=300, blank=True)
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["recipient", "is_read"])]

    def __str__(self):
        return self.title


class PushSubscription(TimeStampedModel):
    """A browser/device that accepted web push notifications for a user."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="push_subscriptions")
    endpoint = models.URLField(max_length=600, unique=True)
    p256dh = models.CharField(max_length=200)
    auth = models.CharField(max_length=100)
    user_agent = models.CharField(max_length=300, blank=True)
    last_used_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"Push subscription for {self.user}"


class SmsMessage(models.Model):
    """Every text message the site sends (see notifications/sms.py), with its cost, so the owner can see the spend."""

    class Status(models.TextChoices):
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"
        SKIPPED = "skipped", "Not sent (daily limit or SMS switched off)"

    to = models.CharField(max_length=20, db_index=True)
    body = models.TextField()
    purpose = models.CharField(max_length=40, blank=True, help_text="e.g. technician accepted, sign-in code")
    status = models.CharField(max_length=10, choices=Status.choices)
    provider_id = models.CharField(max_length=100, blank=True)
    cost = models.CharField(max_length=30, blank=True, help_text="As reported by the SMS provider, e.g. 'KES 0.8000'")
    error = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"SMS to {self.to} ({self.status})"
