"""
Materials and stock: suppliers, materials, stock held at each store (office),
a ledger of every movement, purchase orders, and materials used on jobs.
Stock levels are only ever changed through services.move(), which writes the
ledger line and the new level in one transaction.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models

from apps.core.models import TimeStampedModel
from apps.core.utils import generate_reference

QTY = {"max_digits": 12, "decimal_places": 2}
MONEY = {"max_digits": 14, "decimal_places": 2, "default": Decimal("0")}


class Supplier(TimeStampedModel):
    name = models.CharField(max_length=150, unique=True)
    contact_person = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    kra_pin = models.CharField("KRA PIN / TIN", max_length=20, blank=True)
    address = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Store(models.Model):
    name = models.CharField(max_length=100, unique=True)
    office = models.ForeignKey("core.Office", on_delete=models.SET_NULL, null=True, blank=True, related_name="stores")
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="stores")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Material(TimeStampedModel):
    class Category(models.TextChoices):
        ELECTRICAL = "electrical", "Electrical"
        PLUMBING = "plumbing", "Plumbing"
        SOLAR = "solar", "Solar and backup power"
        GENERAL = "general", "General / consumables"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    code = models.CharField("item code", max_length=40, unique=True, help_text="Your stock code or barcode")
    name = models.CharField(max_length=150)
    category = models.CharField(max_length=12, choices=Category.choices, default=Category.ELECTRICAL, db_index=True)
    unit = models.CharField(max_length=20, default="pcs", help_text="pcs, m, roll, box, kg, litre…")
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="+")
    cost_price = models.DecimalField("average cost", validators=[MinValueValidator(Decimal("0"))], **MONEY,
                                     help_text="Updated automatically from goods received")
    sell_price = models.DecimalField("selling price", validators=[MinValueValidator(Decimal("0"))], **MONEY)
    reorder_level = models.DecimalField(default=Decimal("0"), validators=[MinValueValidator(Decimal("0"))], **QTY,
                                        help_text="Warn when stock in any store falls to this")
    preferred_supplier = models.ForeignKey(Supplier, on_delete=models.SET_NULL, null=True, blank=True, related_name="materials")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.code})"


class StockLevel(models.Model):
    material = models.ForeignKey(Material, on_delete=models.CASCADE, related_name="levels")
    store = models.ForeignKey(Store, on_delete=models.CASCADE, related_name="levels")
    quantity = models.DecimalField(default=Decimal("0"), **QTY)

    class Meta:
        unique_together = [("material", "store")]

    @property
    def is_low(self):
        return self.material.reorder_level > 0 and self.quantity <= self.material.reorder_level


class PurchaseOrder(TimeStampedModel):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SENT = "sent", "Sent to supplier"
        PARTIAL = "partial", "Partly received"
        RECEIVED = "received", "Received"
        CANCELLED = "cancelled", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    number = models.CharField(max_length=40, unique=True, editable=False)
    supplier = models.ForeignKey(Supplier, on_delete=models.PROTECT, related_name="orders")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="orders", help_text="Where the goods will be delivered")
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    expected_on = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, help_text="Shown on the order")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.number

    def save(self, *args, **kwargs):
        if not self.number:
            self.number = generate_reference(PurchaseOrder, "PO", field="number")
        super().save(*args, **kwargs)

    @property
    def total(self):
        return sum((l.quantity * l.unit_cost for l in self.lines.all()), Decimal("0"))


class PurchaseOrderLine(models.Model):
    order = models.ForeignKey(PurchaseOrder, on_delete=models.CASCADE, related_name="lines")
    material = models.ForeignKey(Material, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **QTY)
    unit_cost = models.DecimalField(validators=[MinValueValidator(Decimal("0"))], **MONEY)
    received = models.DecimalField(default=Decimal("0"), **QTY)

    @property
    def outstanding(self):
        return max(self.quantity - self.received, Decimal("0"))

    @property
    def line_total(self):
        return self.quantity * self.unit_cost


class StockMovement(models.Model):
    class Kind(models.TextChoices):
        RECEIVED = "received", "Received from supplier"
        ISSUED = "issued", "Used on a job"
        RETURNED = "returned", "Returned from a job"
        ADJUSTED = "adjusted", "Stock count adjustment"
        TRANSFER_OUT = "xfer_out", "Transferred out"
        TRANSFER_IN = "xfer_in", "Transferred in"
        OPENING = "opening", "Opening stock"

    material = models.ForeignKey(Material, on_delete=models.PROTECT, related_name="movements")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="movements")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    quantity = models.DecimalField(help_text="Positive adds stock, negative removes it", **QTY)
    unit_cost = models.DecimalField(**MONEY)
    balance_after = models.DecimalField(**QTY)
    job = models.ForeignKey("network.FieldJob", on_delete=models.PROTECT, null=True, blank=True, related_name="stock_movements")
    order = models.ForeignKey(PurchaseOrder, on_delete=models.PROTECT, null=True, blank=True, related_name="movements")
    note = models.CharField(max_length=200, blank=True)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at", "-pk"]


class JobMaterial(models.Model):
    """Materials used on a field job, issued from a store. Returns reduce the quantity used."""
    job = models.ForeignKey("network.FieldJob", on_delete=models.CASCADE, related_name="materials")
    material = models.ForeignKey(Material, on_delete=models.PROTECT, related_name="job_uses")
    store = models.ForeignKey(Store, on_delete=models.PROTECT, related_name="+")
    quantity = models.DecimalField(validators=[MinValueValidator(Decimal("0.01"))], **QTY)
    returned = models.DecimalField(default=Decimal("0"), **QTY)
    unit_cost = models.DecimalField(**MONEY)
    unit_price = models.DecimalField(**MONEY)
    issued_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    issued_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["issued_at"]

    @property
    def used(self):
        return self.quantity - self.returned

    @property
    def cost(self):
        return self.used * self.unit_cost
