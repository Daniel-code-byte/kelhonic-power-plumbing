import uuid

from django.conf import settings
from django.db import models

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.core.storage import RandomFilename, get_private_storage
from apps.core.utils import generate_reference
from apps.core.validators import validate_attachment_upload


class CountryChoice(models.TextChoices):
    KENYA = "KE", "Kenya"
    NIGERIA = "NG", "Nigeria"
    OTHER = "OT", "Other"


class Enquiry(TimeStampedModel, SoftDeleteModel):
    class Status(models.TextChoices):
        NEW = "new", "New"
        CONTACTED = "contacted", "Contacted"
        ASSESSMENT_REQUIRED = "assessment_required", "Assessment Required"
        QUOTATION_IN_PROGRESS = "quotation_in_progress", "Quotation in Progress"
        QUOTATION_SENT = "quotation_sent", "Quotation Sent"
        NEGOTIATION = "negotiation", "Negotiation"
        WON = "won", "Won"
        LOST = "lost", "Lost"
        ARCHIVED = "archived", "Archived"

    class ProjectType(models.TextChoices):
        RESIDENTIAL = "residential", "Residential"
        COMMERCIAL = "commercial", "Commercial"
        INDUSTRIAL = "industrial", "Industrial"
        INSTITUTIONAL = "institutional", "Institutional"
        GOVERNMENT = "government", "Government"
        OTHER = "other", "Other"

    class ContactMethod(models.TextChoices):
        EMAIL = "email", "Email"
        PHONE = "phone", "Phone call"
        WHATSAPP = "whatsapp", "WhatsApp"

    class BudgetCurrency(models.TextChoices):
        KES = "KES", "KES"
        NGN = "NGN", "NGN"

    class Source(models.TextChoices):
        WEBSITE_QUOTE = "website_quote", "Website — quote form"
        CHAT = "chat", "Website — chat assistant"
        MANUAL = "manual", "Entered by staff"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)

    full_name = models.CharField(max_length=150)
    organisation = models.CharField("company or organisation", max_length=200, blank=True)
    email = models.EmailField(db_index=True)
    phone = models.CharField(max_length=30)
    country = models.CharField(max_length=2, choices=CountryChoice.choices, db_index=True)
    county_state = models.CharField("county or state", max_length=100)
    city = models.CharField(max_length=100)
    project_location = models.CharField(max_length=255)
    project_type = models.CharField(max_length=20, choices=ProjectType.choices)
    service = models.ForeignKey(
        "services.ServiceCategory", on_delete=models.PROTECT, related_name="enquiries", verbose_name="required service"
    )
    description = models.TextField("project description")
    estimated_budget = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    budget_currency = models.CharField(max_length=3, choices=BudgetCurrency.choices, blank=True)
    preferred_start_date = models.DateField(null=True, blank=True)
    preferred_contact_method = models.CharField(max_length=10, choices=ContactMethod.choices, default=ContactMethod.EMAIL)
    attachment = models.FileField(
        upload_to=RandomFilename("enquiries"),
        storage=get_private_storage,
        blank=True,
        validators=[validate_attachment_upload],
    )
    attachment_original_name = models.CharField(max_length=255, blank=True)
    consent_given = models.BooleanField(default=False)
    consent_at = models.DateTimeField(null=True, blank=True)

    # Workflow (managed in the dashboard)
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.NEW, db_index=True)
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="assigned_enquiries"
    )
    follow_up_date = models.DateField(null=True, blank=True)
    source = models.CharField(max_length=20, choices=Source.choices, default=Source.WEBSITE_QUOTE)

    # Request metadata for abuse investigation
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name_plural = "enquiries"
        indexes = [models.Index(fields=["status", "country", "service"])]

    def __str__(self):
        return f"{self.reference} — {self.full_name}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(Enquiry, "ENQ")
        super().save(*args, **kwargs)


class EnquiryNote(TimeStampedModel):
    """Internal-only notes. Never exposed to the public or client portal."""

    enquiry = models.ForeignKey(Enquiry, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    body = models.TextField()

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Note on {self.enquiry.reference}"
