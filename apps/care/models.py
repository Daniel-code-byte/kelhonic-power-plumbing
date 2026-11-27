"""
After-sales care: workmanship warranty claims and maintenance plans with
scheduled visits. Visits become ordinary field jobs, so they follow the
same approval, payment and sign-off rules as any other job.
"""
import calendar
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone
from django.utils.text import slugify
from django.utils.translation import gettext_lazy as _

from apps.core.models import TimeStampedModel
from apps.core.utils import generate_reference


def add_months(d, months):
    m = d.month - 1 + months
    y, m = d.year + m // 12, m % 12 + 1
    return d.replace(year=y, month=m, day=min(d.day, calendar.monthrange(y, m)[1]))


class WarrantyClaim(TimeStampedModel):
    class Status(models.TextChoices):
        NEW = "new", "New"
        REVIEWING = "reviewing", "Being reviewed"
        APPROVED = "approved", "Accepted — repair visit booked"
        REJECTED = "rejected", "Not covered"
        RESOLVED = "resolved", "Resolved"

    OPEN = (Status.NEW, Status.REVIEWING, Status.APPROVED)

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    job = models.ForeignKey("network.FieldJob", on_delete=models.PROTECT, related_name="warranty_claims")
    customer_name = models.CharField(max_length=150)
    phone = models.CharField(max_length=30)
    description = models.TextField()
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW, db_index=True)
    within_warranty = models.BooleanField(default=True, help_text="Was the job still under warranty when claimed?")
    office_notes = models.TextField(blank=True)
    resolution = models.TextField(blank=True, help_text="What was done (shown to the customer on the tracking page)")
    repair_job = models.ForeignKey("network.FieldJob", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                   help_text="The free repair visit, if one was booked")
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} — {self.customer_name}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(WarrantyClaim, "WAR")
        super().save(*args, **kwargs)


class MaintenancePlan(TimeStampedModel):
    name = models.CharField(_("name"), max_length=120)
    name_sw = models.CharField("Name (Kiswahili)", max_length=120, blank=True)
    slug = models.SlugField(max_length=140, unique=True, blank=True)
    trade = models.CharField(max_length=12, choices=[("electrical", "Electrical"), ("plumbing", "Plumbing"), ("both", "Electrical and plumbing")])
    summary = models.CharField(max_length=250)
    summary_sw = models.CharField("Summary (Kiswahili)", max_length=250, blank=True)
    includes = models.TextField(help_text="One item per line")
    includes_sw = models.TextField("Includes (Kiswahili)", blank=True)
    visits_per_year = models.PositiveSmallIntegerField(default=2, validators=[MinValueValidator(1), MaxValueValidator(12)])
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="maintenance_plans")
    price_per_year = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    is_active = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["country__name", "order", "name"]

    def __str__(self):
        return f"{self.name} ({self.country.code})"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(f"{self.name}-{self.country.code}")[:120] or "plan"
            slug, n = base, 2
            while MaintenancePlan.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)

    @property
    def price_with_tax(self):
        """What the customer actually pays: the invoice adds the country's tax to price_per_year."""
        from decimal import ROUND_HALF_UP, Decimal
        rate = self.country.default_tax_rate or Decimal("0")
        return (self.price_per_year * (1 + rate / 100)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @property
    def price_display(self):
        """Price as shown to customers: the full amount payable, tax included."""
        from apps.core.money import format_money
        return format_money(self.price_with_tax, self.country.currency)

    @property
    def tax_note(self):
        rate = self.country.default_tax_rate
        if not rate:
            return ""
        return f"incl. {rate.normalize():f}% {self.country.tax_label}"

    @property
    def interval_months(self):
        return max(1, 12 // self.visits_per_year)

    def includes_list(self, lang="en"):
        text = self.includes_sw if lang == "sw" and self.includes_sw else self.includes
        return [x.strip() for x in text.splitlines() if x.strip()]


class PlanSubscription(TimeStampedModel):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        ACTIVE = "active", "Active"
        PAUSED = "paused", "Paused"
        CANCELLED = "cancelled", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    plan = models.ForeignKey(MaintenancePlan, on_delete=models.PROTECT, related_name="subscriptions")
    customer_name = models.CharField(_("Full name"), max_length=150)
    phone = models.CharField(_("Phone number"), max_length=30)
    email = models.EmailField(_("Email (optional)"), blank=True)
    town = models.ForeignKey("network.Town", on_delete=models.PROTECT, related_name="+", verbose_name=_("Town"))
    location_detail = models.CharField(_("Estate, street or building"), max_length=250)
    property_note = models.CharField(_("Anything we should know about the property? (optional)"), max_length=500, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REQUESTED, db_index=True)
    start_date = models.DateField(null=True, blank=True)
    next_visit_on = models.DateField(null=True, blank=True, db_index=True)
    visits_done = models.PositiveSmallIntegerField(default=0)
    preferred_professional = models.ForeignKey("network.Professional", on_delete=models.SET_NULL, null=True, blank=True,
                                               related_name="plan_subscriptions",
                                               help_text="Visits are assigned to this technician automatically")
    current_job = models.ForeignKey("network.FieldJob", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    invoice = models.ForeignKey("invoices.Invoice", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    notes = models.TextField(blank=True)
    consent_given = models.BooleanField(default=False)
    language = models.CharField(max_length=5, default="en")
    activated_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} — {self.customer_name}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(PlanSubscription, "PLAN")
        super().save(*args, **kwargs)

    @property
    def renews_on(self):
        return add_months(self.start_date, 12) if self.start_date else None

    @property
    def visit_due_soon(self):
        return bool(self.status == self.Status.ACTIVE and self.next_visit_on and
                    self.next_visit_on <= timezone.localdate() + timedelta(days=7))


class ServiceContract(TimeStampedModel):
    """A commercial maintenance contract (school, hospital, estate) covering one or more sites."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        ENDED = "ended", "Ended"

    class Billing(models.TextChoices):
        MONTHLY = "1", "Monthly"
        QUARTERLY = "3", "Every 3 months"
        HALF = "6", "Every 6 months"
        ANNUAL = "12", "Yearly"

    class Trade(models.TextChoices):
        ELECTRICAL = "electrical", "Electrical"
        PLUMBING = "plumbing", "Plumbing"
        BOTH = "both", "Electrical and plumbing"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, related_name="contracts")
    name = models.CharField(max_length=150, help_text="e.g. Lorroki Schools electrical maintenance 2027")
    trade = models.CharField(max_length=12, choices=Trade.choices, default=Trade.BOTH)
    scope = models.TextField(help_text="What's covered: one item per line. Shown to staff on every visit.")
    start_date = models.DateField()
    end_date = models.DateField()
    billing = models.CharField(max_length=2, choices=Billing.choices, default=Billing.MONTHLY)
    amount_per_period = models.DecimalField("amount per billing period (before tax)", max_digits=14, decimal_places=2,
                                            validators=[MinValueValidator(Decimal("0.01"))])
    payment_days = models.PositiveSmallIntegerField("payment terms (days)", default=14)
    visits_per_year = models.PositiveSmallIntegerField("routine visits per site per year", default=4,
                                                       validators=[MinValueValidator(0), MaxValueValidator(52)])
    response_hours = models.PositiveSmallIntegerField("call-out response time (hours)", default=24,
                                                      validators=[MinValueValidator(1), MaxValueValidator(168)])
    default_professional = models.ForeignKey("network.Professional", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    account_manager = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT, db_index=True)
    next_bill_on = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True, help_text="Internal")
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} — {self.name}"

    def save(self, *args, **kwargs):
        if not self.reference:
            from apps.core.utils import generate_reference
            self.reference = generate_reference(ServiceContract, "CON")
        super().save(*args, **kwargs)

    @property
    def months(self):
        return int(self.billing)

    @property
    def currency(self):
        return self.client.country.currency

    @property
    def scope_list(self):
        return [l.strip("-• ").strip() for l in self.scope.splitlines() if l.strip()]

    @property
    def annual_value(self):
        return self.amount_per_period * 12 / self.months

    @property
    def visit_value(self):
        """Pre-tax value of one routine visit, used for technician payouts."""
        sites = max(1, self.sites.filter(is_active=True).count())
        visits = max(1, self.visits_per_year) * sites
        return (self.annual_value / visits).quantize(Decimal("0.01"))


class ContractSite(models.Model):
    contract = models.ForeignKey(ServiceContract, on_delete=models.CASCADE, related_name="sites")
    name = models.CharField(max_length=150, help_text="e.g. Main campus, Girls' dormitory block")
    town = models.ForeignKey("network.Town", on_delete=models.PROTECT, related_name="+")
    address = models.CharField(max_length=250, help_text="Building, road and landmarks")
    contact_name = models.CharField(max_length=120, blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    site_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    site_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    professional = models.ForeignKey("network.Professional", on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                     help_text="Leave empty to use the contract's technician")
    next_visit_on = models.DateField(null=True, blank=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name} ({self.town.name})"

    @property
    def technician(self):
        return self.professional or self.contract.default_professional


class ContractInvoice(models.Model):
    contract = models.ForeignKey(ServiceContract, on_delete=models.CASCADE, related_name="billing_runs")
    invoice = models.OneToOneField("invoices.Invoice", on_delete=models.PROTECT, related_name="contract_run")
    period_start = models.DateField()
    period_end = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-period_start"]
        unique_together = [("contract", "period_start")]
