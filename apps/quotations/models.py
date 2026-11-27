"""
Quotations. Stored totals are always produced by
apps.quotations.services.recalculate() — never typed in by hand.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.core.money import ZERO, line_total
from apps.core.utils import generate_reference

MONEY = {"max_digits": 16, "decimal_places": 2, "default": ZERO}


class Quotation(TimeStampedModel, SoftDeleteModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING_APPROVAL = "pending_approval", "Pending Approval"
        APPROVED = "approved", "Approved"
        SENT = "sent", "Sent"
        ACCEPTED = "accepted", "Accepted"
        REJECTED = "rejected", "Rejected"
        EXPIRED = "expired", "Expired"

    EDITABLE_STATUSES = {Status.DRAFT}

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    number = models.CharField("quotation number", max_length=40, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="quotations")
    enquiry = models.ForeignKey(
        "enquiries.Enquiry", on_delete=models.SET_NULL, null=True, blank=True, related_name="quotations"
    )
    service_category = models.ForeignKey(
        "services.ServiceCategory", on_delete=models.PROTECT, related_name="quotations"
    )
    project_title = models.CharField(max_length=200)
    project_location = models.CharField(max_length=255)
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="quotations")
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="quotations")
    issue_date = models.DateField()
    expiry_date = models.DateField()
    service_description = models.TextField(blank=True)

    tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=ZERO,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )
    discount = models.DecimalField(validators=[MinValueValidator(Decimal("0"))], **MONEY)
    subtotal = models.DecimalField(editable=False, **MONEY)
    tax_amount = models.DecimalField(editable=False, **MONEY)
    grand_total = models.DecimalField(editable=False, **MONEY)

    terms_and_conditions = models.TextField(blank=True)
    payment_terms = models.TextField(blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    revision = models.PositiveIntegerField(default=0)
    prepared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="prepared_quotations"
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="approved_quotations"
    )
    approved_at = models.DateTimeField(null=True, blank=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-issue_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(expiry_date__gte=models.F("issue_date")), name="quote_expiry_after_issue"),
            models.CheckConstraint(condition=models.Q(discount__gte=0), name="quote_discount_non_negative"),
        ]
        indexes = [models.Index(fields=["status", "country"])]

    def __str__(self):
        return f"{self.number} — {self.project_title}"

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = generate_reference(Quotation, "QUO", field="number")
        super().save(*args, **kwargs)

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.country_id and self.currency_id and self.country.currency_id != self.currency_id:
            raise ValidationError({"currency": f"{self.country.name} quotations must be in {self.country.currency.code}."})
        if self.issue_date and self.expiry_date and self.expiry_date < self.issue_date:
            raise ValidationError({"expiry_date": "Expiry date cannot be before the issue date."})

    @property
    def is_editable(self):
        return self.status in self.EDITABLE_STATUSES


class QuotationItem(TimeStampedModel):
    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=300)
    quantity = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    unit = models.CharField(max_length=30, default="pcs", help_text="e.g. pcs, m, roll, lot, day")
    unit_price = models.DecimalField(max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name="quote_item_qty_positive"),
            models.CheckConstraint(condition=models.Q(unit_price__gte=0), name="quote_item_price_non_negative"),
        ]

    def __str__(self):
        return self.description

    @property
    def line_total(self):
        return line_total(self.quantity, self.unit_price)


class QuotationRevision(models.Model):
    """Immutable snapshot of a quotation taken each time it is revised."""

    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="revisions")
    revision_number = models.PositiveIntegerField()
    snapshot = models.JSONField()
    reason = models.CharField(max_length=300, blank=True)
    changed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-revision_number"]
        constraints = [models.UniqueConstraint(fields=["quotation", "revision_number"], name="uniq_quote_revision")]

    def __str__(self):
        return f"{self.quotation.number} rev {self.revision_number}"


class QuotationSignature(models.Model):
    """The client's electronic acceptance of one revision of a quotation.

    Stores who signed, how (typed name, optional drawn signature), when, from where, and a SHA-256
    fingerprint of the exact quotation content they saw, so later edits can never be passed off as signed.
    """

    class Method(models.TextChoices):
        PORTAL = "portal", "Client portal"
        LINK = "link", "Secure email link"

    quotation = models.ForeignKey(Quotation, on_delete=models.CASCADE, related_name="signatures")
    revision = models.PositiveIntegerField()
    signer_name = models.CharField("full name", max_length=120)
    signer_title = models.CharField("position", max_length=120, blank=True)
    signer_email = models.EmailField(blank=True)
    signature_png = models.BinaryField(null=True, blank=True, editable=False)
    agreed_terms = models.BooleanField(default=False)
    document_hash = models.CharField(max_length=64)
    method = models.CharField(max_length=10, choices=Method.choices)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                             related_name="quotation_signatures")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    signed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-signed_at"]
        constraints = [models.UniqueConstraint(fields=["quotation", "revision"], name="uniq_quote_signature_per_revision")]

    def __str__(self):
        return f"{self.quotation.number} rev {self.revision} signed by {self.signer_name}"
