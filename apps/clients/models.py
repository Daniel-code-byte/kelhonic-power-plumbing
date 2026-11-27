import uuid

from django.conf import settings
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.core.utils import generate_reference


class Client(TimeStampedModel, SoftDeleteModel):
    class Category(models.TextChoices):
        INDIVIDUAL = "individual", "Individual / homeowner"
        BUSINESS = "business", "Business"
        INSTITUTION = "institution", "Institution"
        GOVERNMENT = "government", "Government"
        DEVELOPER = "developer", "Real estate developer"
        CONTRACTOR = "contractor", "Construction company"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    client_number = models.CharField("client ID", max_length=40, unique=True, editable=False)
    name = models.CharField("client name", max_length=150)
    organisation = models.CharField(max_length=200, blank=True)
    email = models.EmailField(blank=True, help_text="Optional for walk-in and field customers; receipts are emailed when present.")
    phone = models.CharField(max_length=30)
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="clients")
    county_state = models.CharField("county or state", max_length=100, blank=True)
    city = models.CharField(max_length=100, blank=True)
    physical_address = models.TextField(blank=True)
    category = models.CharField(max_length=20, choices=Category.choices, default=Category.INDIVIDUAL, db_index=True)
    kra_pin = models.CharField("KRA PIN", max_length=11, blank=True,
                               help_text="Kenyan clients: printed on tax invoices and sent to KRA eTIMS")
    registration_details = models.CharField(max_length=200, blank=True, help_text="Optional company registration / tax details")
    notes = models.TextField(blank=True, help_text="Internal only — never shown in the client portal")

    portal_user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="client_profile"
    )
    source_enquiry = models.ForeignKey(
        "enquiries.Enquiry", on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+"
    )

    class Meta:
        ordering = ["name"]
        constraints = [
            # Prevent duplicate active clients with the same email (case-insensitive).
            models.UniqueConstraint(
                Lower("email"), condition=models.Q(is_archived=False), name="uniq_active_client_email"
            ),
        ]
        indexes = [models.Index(fields=["country", "category"])]

    def __str__(self):
        return f"{self.name}{f' ({self.organisation})' if self.organisation else ''}"

    def save(self, *args, **kwargs):
        if not self.client_number:
            self.client_number = generate_reference(Client, "CLT", field="client_number")
        self.email = self.email.strip().lower()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.organisation or self.name
