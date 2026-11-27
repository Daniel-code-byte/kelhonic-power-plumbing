"""
Invoices. Totals come from apps.invoices.services.recalculate(); amount_paid
and payment status come from recorded payments via refresh_payment_status().
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.core.money import ZERO, line_total, q2
from apps.core.utils import generate_reference

MONEY = {"max_digits": 16, "decimal_places": 2, "default": ZERO}


class InvoiceQuerySet(models.QuerySet):
    def countable(self):
        """Invoices that represent real amounts owed (not drafts, not cancelled, not archived)."""
        return self.filter(is_archived=False).exclude(status__in=[Invoice.Status.DRAFT, Invoice.Status.CANCELLED])

    def outstanding(self):
        return self.countable().filter(status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID, Invoice.Status.OVERDUE])


class Invoice(TimeStampedModel, SoftDeleteModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ISSUED = "issued", "Issued"
        PARTIALLY_PAID = "partially_paid", "Partially Paid"
        PAID = "paid", "Paid"
        OVERDUE = "overdue", "Overdue"
        CANCELLED = "cancelled", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    number = models.CharField("invoice number", max_length=40, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="invoices")
    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, null=True, blank=True, related_name="invoices")
    quotation = models.ForeignKey("quotations.Quotation", on_delete=models.SET_NULL, null=True, blank=True, related_name="invoices")
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="invoices")
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="invoices")
    issue_date = models.DateField(default=timezone.localdate)
    due_date = models.DateField()

    tax_rate = models.DecimalField(
        max_digits=5, decimal_places=2, default=ZERO,
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
    )
    discount = models.DecimalField(validators=[MinValueValidator(Decimal("0"))], **MONEY)
    subtotal = models.DecimalField(editable=False, **MONEY)
    tax_amount = models.DecimalField(editable=False, **MONEY)
    total = models.DecimalField(editable=False, **MONEY)
    amount_paid = models.DecimalField(editable=False, **MONEY)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT, db_index=True)
    notes = models.TextField(blank=True, help_text="Shown on the invoice")
    terms_and_conditions = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    issued_at = models.DateTimeField(null=True, blank=True)

    objects = InvoiceQuerySet.as_manager()

    class Meta:
        ordering = ["-issue_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(due_date__gte=models.F("issue_date")), name="invoice_due_after_issue"),
            models.CheckConstraint(condition=models.Q(amount_paid__gte=0), name="invoice_paid_non_negative"),
        ]
        indexes = [models.Index(fields=["status", "country", "due_date"])]

    def __str__(self):
        return f"{self.number} — {self.client}"

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = generate_reference(Invoice, "INV", field="number")
        super().save(*args, **kwargs)

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.country_id and self.currency_id and self.country.currency_id != self.currency_id:
            raise ValidationError({"currency": f"{self.country.name} invoices must be in {self.country.currency.code}."})

    @property
    def etims_sale(self):
        """The KRA eTIMS record for this invoice, if it was reported."""
        return self.etims_submissions.filter(kind="sale").first()

    @property
    def etims_credits(self):
        return list(self.etims_submissions.filter(kind="credit"))

    @property
    def outstanding(self):
        return max(q2(self.total - self.amount_paid), ZERO)


class InvoiceItem(TimeStampedModel):
    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=300)
    quantity = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    unit = models.CharField(max_length=30, default="pcs")
    unit_price = models.DecimalField(max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]
        constraints = [models.CheckConstraint(condition=models.Q(quantity__gt=0), name="invoice_item_qty_positive")]

    def __str__(self):
        return self.description

    @property
    def line_total(self):
        return line_total(self.quantity, self.unit_price)
