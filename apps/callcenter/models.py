"""
Call-back desk: customers ask Kelhonic to call them; staff work a queue,
call from their own phones, and record every attempt and the outcome.
"""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from apps.core.utils import generate_reference

MAX_NO_ANSWER = 3  # after this many unanswered attempts a request is marked unreachable


class CallbackRequest(models.Model):
    class Topic(models.TextChoices):
        QUOTE = "quote", _("A quote for new work")
        REPAIR = "repair", _("A fault or repair")
        TECHNICIAN = "technician", _("Booking a technician")
        PAYMENT = "payment", _("An invoice or payment")
        PROJECT = "project", _("An ongoing project")
        COMPLAINT = "complaint", _("A complaint")
        OTHER = "other", _("Something else")

    class When(models.TextChoices):
        ASAP = "asap", _("As soon as possible")
        MORNING = "morning", _("Morning (8am to 12pm)")
        AFTERNOON = "afternoon", _("Afternoon (12pm to 5pm)")

    class Status(models.TextChoices):
        NEW = "new", "Waiting"
        ASSIGNED = "assigned", "Assigned"
        SCHEDULED = "scheduled", "Call again later"
        COMPLETED = "completed", "Completed"
        UNREACHABLE = "unreachable", "Unreachable"
        CANCELLED = "cancelled", "Cancelled"

    class Priority(models.TextChoices):
        URGENT = "urgent", "Urgent"
        HIGH = "high", "High"
        NORMAL = "normal", "Normal"

    class Source(models.TextChoices):
        WEBSITE = "website", "Website form"
        CHAT = "chat", "Chat assistant"
        PHONE = "phone", "Phone call received"
        STAFF = "staff", "Added by staff"

    class Outcome(models.TextChoices):
        RESOLVED = "resolved", "Question answered"
        QUOTE = "quote", "Quote request created"
        TECHNICIAN = "technician", "Technician booked"
        PAYMENT = "payment", "Helped with payment"
        PROJECT = "project", "Project update given"
        COMPLAINT = "complaint", "Complaint handled"
        NOT_INTERESTED = "not_interested", "Customer no longer needs help"
        WRONG_NUMBER = "wrong_number", "Wrong number"
        OTHER = "other", "Other"

    OPEN = (Status.NEW, Status.ASSIGNED, Status.SCHEDULED)

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    full_name = models.CharField(_("Full name"), max_length=150)
    phone = models.CharField(_("Phone number"), max_length=30)
    email = models.EmailField(_("Email (optional)"), blank=True)
    country = models.CharField(_("Country"), max_length=2, choices=[("KE", "Kenya"), ("NG", "Nigeria")], default="KE")
    location = models.CharField(_("Town or area (optional)"), max_length=120, blank=True)
    topic = models.CharField(_("What is it about?"), max_length=20, choices=Topic.choices, default=Topic.OTHER)
    preferred_time = models.CharField(_("When should we call?"), max_length=12, choices=When.choices, default=When.ASAP)
    message = models.TextField(_("Anything we should know before we call? (optional)"), blank=True, max_length=1000)
    language = models.CharField(max_length=5, default="en")
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.WEBSITE)

    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW, db_index=True)
    priority = models.CharField(max_length=8, choices=Priority.choices, default=Priority.NORMAL, db_index=True)
    assigned_to = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                    related_name="callbacks")
    due_at = models.DateTimeField(db_index=True, help_text="When the customer should be called by")
    outcome = models.CharField(max_length=20, choices=Outcome.choices, blank=True)
    outcome_note = models.TextField(blank=True)
    enquiry = models.ForeignKey("enquiries.Enquiry", null=True, blank=True, on_delete=models.SET_NULL, related_name="callbacks")
    first_contact_at = models.DateTimeField(null=True, blank=True, help_text="First time a staff member called")
    completed_at = models.DateTimeField(null=True, blank=True)

    consent_given = models.BooleanField(default=False)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "call-back request"

    def __str__(self):
        return f"{self.reference} — {self.full_name}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(CallbackRequest, "CALL")
        if not self.due_at:
            from .hours import due_time
            self.due_at = due_time(self.priority, self.preferred_time, country=self.country)
        super().save(*args, **kwargs)

    @property
    def is_open(self):
        return self.status in self.OPEN

    @property
    def is_overdue(self):
        return self.is_open and self.due_at < timezone.now()

    @property
    def no_answer_count(self):
        return self.attempts.filter(result__in=CallAttempt.NOT_REACHED).count()

    @property
    def tel(self):
        import re
        digits = re.sub(r"[^\d+]", "", self.phone)
        if digits.startswith("0"):
            digits = {"KE": "+254", "NG": "+234"}.get(self.country, "") + digits[1:]
        return digits

    @property
    def whatsapp(self):
        return self.tel.lstrip("+")


class CallAttempt(models.Model):
    class Result(models.TextChoices):
        ANSWERED = "answered", "Spoke to the customer"
        NO_ANSWER = "no_answer", "No answer"
        BUSY = "busy", "Line busy"
        VOICEMAIL = "voicemail", "Left a voicemail / message"
        SWITCHED_OFF = "switched_off", "Phone switched off"
        WRONG_NUMBER = "wrong_number", "Wrong number"

    NOT_REACHED = (Result.NO_ANSWER, Result.BUSY, Result.VOICEMAIL, Result.SWITCHED_OFF)

    request = models.ForeignKey(CallbackRequest, on_delete=models.CASCADE, related_name="attempts")
    agent = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="call_attempts")
    direction = models.CharField(max_length=8, choices=[("out", "We called"), ("in", "Customer called us")], default="out")
    result = models.CharField(max_length=14, choices=Result.choices)
    minutes = models.PositiveSmallIntegerField(null=True, blank=True, help_text="Roughly how long the call took")
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.request.reference}: {self.get_result_display()}"
