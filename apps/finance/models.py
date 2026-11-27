"""
Payments and expenses.

Payments are RECORDED MANUALLY by finance staff. Nothing here processes
M-Pesa or bank transactions. The `channel`, `gateway_*` fields exist so a
verified gateway integration (e.g. M-Pesa Daraja callbacks) can later create
Payment rows with channel=GATEWAY without schema changes.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.utils import timezone

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.core.storage import RandomFilename, get_private_storage
from apps.core.utils import generate_reference
from apps.core.validators import validate_attachment_upload


class PaymentMethod(models.TextChoices):
    BANK_TRANSFER = "bank_transfer", "Bank transfer"
    MPESA = "mpesa", "M-Pesa"
    PAYSTACK = "paystack", "Paystack (online)"
    CASH = "cash", "Cash"
    CARD = "card", "Card"
    NG_BANK_TRANSFER = "ng_bank_transfer", "Nigerian bank transfer"
    OTHER = "other", "Other"


class Payment(TimeStampedModel, SoftDeleteModel):
    class Channel(models.TextChoices):
        MANUAL = "manual", "Recorded manually"
        GATEWAY = "gateway", "Payment gateway (future)"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="payments")
    invoice = models.ForeignKey("invoices.Invoice", on_delete=models.PROTECT, related_name="payments")
    amount = models.DecimalField(max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="payments")
    payment_date = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=20, choices=PaymentMethod.choices)
    transaction_reference = models.CharField(max_length=100, blank=True, help_text="e.g. M-Pesa code or bank reference")
    notes = models.TextField(blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    # Who the receipt is issued to (defaults to the client when not given)
    payer_name = models.CharField(max_length=150, blank=True)
    payer_email = models.EmailField(blank=True)
    payer_phone = models.CharField(max_length=30, blank=True)
    payer_organisation = models.CharField(max_length=200, blank=True)
    payer_tax_pin = models.CharField("payer KRA PIN / TIN", max_length=40, blank=True)

    # Future gateway integration hooks
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.MANUAL)
    gateway_name = models.CharField(max_length=50, blank=True)
    gateway_status = models.CharField(max_length=30, blank=True)
    gateway_payload = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["-payment_date", "-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount__gt=0), name="payment_amount_positive"),
            models.UniqueConstraint(
                fields=["method", "transaction_reference"],
                condition=~models.Q(transaction_reference="") & models.Q(is_archived=False),
                name="uniq_payment_txn_ref_per_method",
            ),
        ]
        indexes = [models.Index(fields=["payment_date", "currency"])]

    def __str__(self):
        return f"{self.reference} — {self.amount} {self.currency.code}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(Payment, "PAY")
        super().save(*args, **kwargs)

    @property
    def receipt_name(self):
        return self.payer_name or self.client.name

    @property
    def receipt_email(self):
        return self.payer_email or self.client.email

    @property
    def channel_detail(self):
        """Human description of how an online payment was made, e.g. 'Visa card ending 4081'."""
        data = self.gateway_payload or {}
        ch = (data.get("channel") or "").replace("_", " ")
        auth = data.get("authorization") or {}
        if auth.get("last4"):
            brand = (auth.get("brand") or auth.get("card_type") or "Card").strip().title()
            return f"{brand} ending {auth['last4']}" + (f" ({auth['bank']})" if auth.get("bank") else "")
        if auth.get("mobile_money_number"):
            return f"Mobile money {auth['mobile_money_number']}"
        return ch.title() if ch else ""


class Expense(TimeStampedModel, SoftDeleteModel):
    class Category(models.TextChoices):
        MATERIALS = "materials", "Materials"
        LABOUR = "labour", "Labour"
        TRANSPORT = "transport", "Transport"
        EQUIPMENT = "equipment", "Equipment"
        TOOLS = "tools", "Tools"
        ACCOMMODATION = "accommodation", "Accommodation"
        ADMINISTRATIVE = "administrative", "Administrative"
        OTHER = "other", "Other"

    class Approval(models.TextChoices):
        PENDING = "pending", "Pending approval"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    category = models.CharField(max_length=20, choices=Category.choices, db_index=True)
    project = models.ForeignKey("projects.Project", on_delete=models.PROTECT, null=True, blank=True, related_name="expenses")
    description = models.CharField(max_length=300)
    supplier = models.CharField(max_length=150, blank=True)
    amount = models.DecimalField(max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="expenses")
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="expenses")
    expense_date = models.DateField(default=timezone.localdate)
    payment_method = models.CharField(max_length=20, choices=PaymentMethod.choices)
    receipt = models.FileField(
        upload_to=RandomFilename("expenses/receipts"), storage=get_private_storage, blank=True,
        validators=[validate_attachment_upload],
    )
    approval_status = models.CharField(max_length=10, choices=Approval.choices, default=Approval.PENDING, db_index=True)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-expense_date", "-created_at"]
        constraints = [models.CheckConstraint(condition=models.Q(amount__gt=0), name="expense_amount_positive")]

    def __str__(self):
        return f"{self.reference} — {self.description}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(Expense, "EXP")
        super().save(*args, **kwargs)


class PaystackTransaction(TimeStampedModel):
    """
    One Paystack checkout attempt for an invoice. A Payment row is created
    only after the transaction is VERIFIED server-side with Paystack
    (callback verify or signed webhook) and the amount and currency match.
    """

    class Status(models.TextChoices):
        INITIALIZED = "initialized", "Initialised"
        SUCCESS = "success", "Successful"
        FAILED = "failed", "Failed"
        ABANDONED = "abandoned", "Abandoned"
        MISMATCH = "mismatch", "Amount/currency mismatch"

    reference = models.CharField(max_length=60, unique=True)
    invoice = models.ForeignKey("invoices.Invoice", on_delete=models.PROTECT, related_name="paystack_transactions")
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=16, decimal_places=2)
    currency = models.CharField(max_length=3)
    email = models.EmailField(help_text="Receipt email")
    receipt_name = models.CharField(max_length=150, blank=True)
    receipt_phone = models.CharField(max_length=30, blank=True)
    receipt_organisation = models.CharField(max_length=200, blank=True)
    receipt_tax_pin = models.CharField(max_length=40, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.INITIALIZED, db_index=True)
    authorization_url = models.URLField(max_length=500, blank=True)
    gateway_response = models.CharField(max_length=200, blank=True)
    channel = models.CharField(max_length=40, blank=True, help_text="card, bank, mobile_money, ...")
    paid_at = models.DateTimeField(null=True, blank=True)
    payment = models.OneToOneField(Payment, on_delete=models.SET_NULL, null=True, blank=True, related_name="paystack")
    raw_verification = models.JSONField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} ({self.get_status_display()})"


class Refund(TimeStampedModel):
    """
    Money returned to a customer against a recorded payment. Two people are
    always involved: one requests, a different person approves. Paystack
    payments are refunded through Paystack; others are paid back manually and
    the transfer reference recorded. Only COMPLETED refunds reduce the amount
    paid on the invoice.
    """

    class Status(models.TextChoices):
        REQUESTED = "requested", "Waiting for approval"
        PROCESSING = "processing", "Sent to Paystack"
        APPROVED = "approved", "Approved — pay back manually"
        COMPLETED = "completed", "Refunded"
        FAILED = "failed", "Failed"
        REJECTED = "rejected", "Rejected"

    class Method(models.TextChoices):
        PAYSTACK = "paystack", "Back to the card / mobile money (Paystack)"
        MANUAL = "manual", "Manual transfer (M-Pesa, bank, cash)"

    OPEN = (Status.REQUESTED, Status.PROCESSING, Status.APPROVED)

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    invoice = models.ForeignKey("invoices.Invoice", on_delete=models.PROTECT, related_name="refunds")
    amount = models.DecimalField(max_digits=16, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="+")
    method = models.CharField(max_length=10, choices=Method.choices)
    reason = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    cancel_invoice = models.BooleanField(default=False, help_text="Cancel the invoice once nothing is left paid on it")
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    transaction_reference = models.CharField(max_length=100, blank=True, help_text="M-Pesa code or bank reference of the refund")
    gateway_id = models.CharField(max_length=60, blank=True, db_index=True)
    gateway_status = models.CharField(max_length=40, blank=True)
    gateway_payload = models.JSONField(null=True, blank=True)
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} — {self.currency.code} {self.amount}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(Refund, "REF")
        super().save(*args, **kwargs)

    @property
    def is_open(self):
        return self.status in self.OPEN
