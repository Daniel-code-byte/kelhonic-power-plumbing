"""
Kelhonic technician network: where Kelhonic has staff, who they are, whether
they are free right now, and every job they bring in.

Money rule built into the data: a customer only ever pays Kelhonic (through an
invoice and Paystack or a recorded payment). Technicians log the job and the
proposed price; the office approves it; the customer pays the company; the
technician is paid by the company afterwards (Payout).
"""
import hashlib
import math
import uuid
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import TimeStampedModel
from apps.core.storage import RandomFilename, get_private_storage
from apps.core.utils import generate_reference
from apps.core.validators import validate_attachment_upload, validate_image_upload

MONEY = dict(max_digits=16, decimal_places=2, default=Decimal("0.00"))


# ---------------------------------------------------------------------------
# Places
# ---------------------------------------------------------------------------
class Region(models.Model):
    """A Kenyan county or a Nigerian state / the FCT."""

    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="regions")
    name = models.CharField(max_length=80)
    code = models.CharField(max_length=10, help_text="County number (Kenya) or state code (Nigeria)")
    kind = models.CharField(max_length=20, default="county", help_text="county, state or territory")
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)

    class Meta:
        ordering = ["country__name", "name"]
        unique_together = [("country", "name")]

    def __str__(self):
        return f"{self.name}, {self.country.name}"


class Town(models.Model):
    """A town, city or neighbourhood with an approximate centre point."""

    region = models.ForeignKey(Region, on_delete=models.PROTECT, related_name="towns")
    name = models.CharField(max_length=100)
    latitude = models.DecimalField(max_digits=9, decimal_places=6)
    longitude = models.DecimalField(max_digits=9, decimal_places=6)
    is_neighbourhood = models.BooleanField(default=False, help_text="A neighbourhood or estate inside a larger town")
    slug = models.SlugField(max_length=140, unique=True, null=True, blank=True, help_text="Used in town page addresses")

    class Meta:
        ordering = ["region__name", "name"]
        unique_together = [("region", "name")]

    def __str__(self):
        return f"{self.name}, {self.region.name}"

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_town_slug(Town, self.name, self.region.name, self.pk)
        super().save(*args, **kwargs)

    @property
    def point(self):
        return float(self.latitude), float(self.longitude)


def unique_town_slug(model, name, region_name, pk=None):
    from django.utils.text import slugify
    base = slugify(name)[:100] or "town"
    for cand in (base, f"{base}-{slugify(region_name)}"[:130]):
        if not model.objects.filter(slug=cand).exclude(pk=pk).exists():
            return cand
    n = 2
    while model.objects.filter(slug=f"{base}-{n}").exclude(pk=pk).exists():
        n += 1
    return f"{base}-{n}"


def haversine_km(a, b):
    """Great-circle distance between two (lat, lng) points in kilometres."""
    lat1, lng1, lat2, lng2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lng2 - lng1) / 2) ** 2
    return 6371.0 * 2 * math.asin(math.sqrt(h))


# ---------------------------------------------------------------------------
# Professionals
# ---------------------------------------------------------------------------
class ProfessionalQuerySet(models.QuerySet):
    def listed(self):
        """Only approved, consenting, currently employed Kelhonic staff appear publicly."""
        return self.filter(
            is_approved=True, is_listed=True, consent_given=True,
            employee__is_archived=False, employee__employment_status__in=["active", "probation"],
        ).select_related("employee", "employee__country").prefetch_related("areas__town__region")


class Professional(TimeStampedModel):
    class Profession(models.TextChoices):
        ELECTRICIAN = "electrician", "Electrician"
        PLUMBER = "plumber", "Plumber"
        BOTH = "both", "Electrician & plumber"

    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        BUSY = "busy", "Busy"
        OFFLINE = "offline", "Offline"

    class Pay(models.TextChoices):
        PERCENT = "percent", "Percentage of each paid job"
        FIXED = "fixed", "Fixed amount per completed job"
        SALARY = "salary", "Salaried (no per-job payout)"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    employee = models.OneToOneField("employees.Employee", on_delete=models.PROTECT, related_name="professional")
    slug = models.SlugField(max_length=120, unique=True, blank=True)
    display_name = models.CharField(max_length=120, help_text="Name shown to customers")
    profession = models.CharField(max_length=20, choices=Profession.choices)
    photo = models.ImageField(upload_to="network/photos/", blank=True, validators=[validate_image_upload],
                              help_text="Clear, recent head-and-shoulders photo in Kelhonic uniform")
    headline = models.CharField(max_length=140, blank=True, help_text="e.g. 'Wiring, solar and fault finding'")
    bio = models.TextField(blank=True)
    years_experience = models.PositiveSmallIntegerField(null=True, blank=True)
    call_phone = models.CharField("phone for calls", max_length=30)
    whatsapp_phone = models.CharField("WhatsApp number", max_length=30, blank=True,
                                      help_text="International format, e.g. 254768294026 or 2348057934964")

    # Verification and publication
    is_approved = models.BooleanField("verified by Kelhonic", default=False)
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    is_listed = models.BooleanField("show on Find a Technician", default=True)
    consent_given = models.BooleanField("employee consented to a public profile", default=False,
                                        help_text="Required by Kenya's Data Protection Act and Nigeria's NDPA before publishing photo and phone.")
    consent_at = models.DateTimeField(null=True, blank=True)

    # Availability
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OFFLINE)
    status_set_at = models.DateTimeField(null=True, blank=True)
    # Last known position while Available with the field app open; used only to offer the nearest requests.
    # Internal: never shown to customers, only the latest point is kept, cleared when the technician goes offline.
    last_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    last_located_at = models.DateTimeField(null=True, blank=True)

    skills = models.ManyToManyField("network.Skill", blank=True, related_name="professionals")

    # Compensation (internal only)
    pay_type = models.CharField(max_length=10, choices=Pay.choices, default=Pay.PERCENT)
    pay_rate = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("30.00"),
                                   help_text="Percent of the job's pre-tax amount, or a fixed amount in the job currency")
    mpesa_phone = models.CharField("M-Pesa number for payouts", max_length=30, blank=True,
                                   help_text="Safaricom number that receives payouts. Leave blank to use the phone for calls.")

    objects = ProfessionalQuerySet.as_manager()

    class Meta:
        ordering = ["display_name"]

    def __str__(self):
        return f"{self.display_name} ({self.get_profession_display()})"

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.display_name)[:100] or "technician"
            slug, n = base, 2
            while Professional.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        if self.consent_given and not self.consent_at:
            self.consent_at = timezone.now()
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("network:profile", args=[self.slug])

    # --- availability -----------------------------------------------------
    @staticmethod
    def expiry_hours():
        from apps.core.models import WebsiteSetting
        return max(1, WebsiteSetting.load().availability_expiry_hours or 4)

    @property
    def status_expires_at(self):
        if not self.status_set_at or self.status == self.Status.OFFLINE:
            return None
        return self.status_set_at + timedelta(hours=self.expiry_hours())

    @property
    def live_status(self):
        """The status customers see: Available/Busy lapse to Offline unless re-confirmed in time."""
        exp = self.status_expires_at
        if exp is None or exp <= timezone.now():
            return self.Status.OFFLINE
        return self.status

    def get_live_status_display(self):
        return dict(self.Status.choices)[self.live_status]

    def set_status(self, status):
        self.status = status
        self.status_set_at = timezone.now()
        fields = ["status", "status_set_at", "updated_at"]
        if status == self.Status.OFFLINE:   # stop keeping their position once they're off duty
            self.last_lat = self.last_lng = self.last_located_at = None
            fields += ["last_lat", "last_lng", "last_located_at"]
        self.save(update_fields=fields)

    # --- public helpers ---------------------------------------------------
    @property
    def is_public(self):
        e = self.employee
        return (self.is_approved and self.is_listed and self.consent_given and not e.is_archived
                and e.employment_status in ("active", "probation"))

    @property
    def does_electrical(self):
        return self.profession in (self.Profession.ELECTRICIAN, self.Profession.BOTH)

    @property
    def does_plumbing(self):
        return self.profession in (self.Profession.PLUMBER, self.Profession.BOTH)

    @property
    def public_photo(self):
        """The technician's profile photo, falling back to their staff photo from Employees."""
        return self.photo or getattr(self.employee, "photo", None) or None

    @property
    def initials(self):
        return "".join(p[0] for p in self.display_name.split()[:2]).upper()

    @property
    def country(self):
        return self.employee.country

    @property
    def wa_number(self):
        return "".join(c for c in (self.whatsapp_phone or "") if c.isdigit())

    def verified_qualifications(self):
        today = timezone.localdate()
        return [q for q in self.qualifications.all()
                if q.status == Qualification.Status.VERIFIED and (q.expires_on is None or q.expires_on >= today)]

    @property
    def verification_badges(self):
        """Short labels customers see, e.g. ['ID checked', 'EPRA licence']. Never numbers or documents."""
        seen, out = set(), []
        for q in self.verified_qualifications():
            label = q.public_label
            if label not in seen:
                seen.add(label)
                out.append(label)
        return out

    def completed_jobs_count(self):
        return self.jobs.filter(status__in=["completed", "confirmed"]).count()

    def rating(self):
        agg = self.reviews.filter(is_published=True).aggregate(avg=models.Avg("rating"), n=models.Count("id"))
        return (round(agg["avg"], 1) if agg["avg"] else None), agg["n"]

    def _jitter(self, area_pk):
        """A fixed small offset (about 0.4–1.5 km) so markers don't stack, derived from ids, never from GPS."""
        h = hashlib.sha256(f"{self.public_id}:{area_pk}".encode()).digest()
        ang = h[0] / 255 * 2 * math.pi
        dist = 0.4 + h[1] / 255 * 1.1
        return dist / 111.0 * math.cos(ang), dist / 111.0 * math.sin(ang)

    def nearest_area(self, point):
        """(area, distance_km, approximate_point) for the service area nearest to a point."""
        best = None
        for a in self.areas.all():
            d = haversine_km(point, a.town.point)
            if best is None or d < best[1]:
                best = (a, d)
        if not best:
            return None
        a, d = best
        dy, dx = self._jitter(a.pk)
        return a, d, (a.town.point[0] + dy, a.town.point[1] + dx)


class ServiceArea(models.Model):
    professional = models.ForeignKey(Professional, on_delete=models.CASCADE, related_name="areas")
    town = models.ForeignKey(Town, on_delete=models.PROTECT, related_name="service_areas")
    neighbourhoods = models.CharField(max_length=250, blank=True, help_text="Estates or neighbourhoods covered, comma-separated")
    radius_km = models.PositiveSmallIntegerField(default=15, validators=[MinValueValidator(1), MaxValueValidator(300)],
                                                 help_text="How far from the town centre this technician will travel")

    class Meta:
        ordering = ["town__name"]
        unique_together = [("professional", "town")]

    def __str__(self):
        return f"{self.professional.display_name} — {self.town}"


class ContactEvent(models.Model):
    """A customer opened a profile or tapped Call / WhatsApp. Used to spot jobs that never reach the office."""

    class Kind(models.TextChoices):
        VIEW = "view", "Profile view"
        CALL = "call", "Call tapped"
        WHATSAPP = "whatsapp", "WhatsApp tapped"

    professional = models.ForeignKey(Professional, on_delete=models.CASCADE, related_name="contacts")
    kind = models.CharField(max_length=10, choices=Kind.choices)
    visitor = models.CharField(max_length=16, blank=True, help_text="Anonymous hash, rotates daily")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["professional", "kind", "created_at"])]


# ---------------------------------------------------------------------------
# Field jobs and payouts
# ---------------------------------------------------------------------------
class FieldJob(TimeStampedModel):
    class Status(models.TextChoices):
        ASSIGNED = "assigned", "Assigned — visit and price the job"
        LOGGED = "logged", "Waiting for office approval"
        APPROVED = "approved", "Approved — waiting for customer payment"
        PAID = "paid", "Paid — work can start"
        IN_PROGRESS = "in_progress", "Work in progress"
        COMPLETED = "completed", "Work completed"
        CONFIRMED = "confirmed", "Completion confirmed"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    professional = models.ForeignKey(Professional, on_delete=models.PROTECT, related_name="jobs")
    service_type = models.CharField(max_length=20, choices=[("electrical", "Electrical"), ("plumbing", "Plumbing")])
    customer_name = models.CharField(max_length=150)
    customer_phone = models.CharField(max_length=30)
    customer_email = models.EmailField(blank=True)
    town = models.ForeignKey(Town, on_delete=models.PROTECT, related_name="jobs")
    location_detail = models.CharField("estate, street or landmark", max_length=250)
    description = models.TextField("what the customer needs")
    assessment = models.TextField("technician's assessment", blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.LOGGED, db_index=True)
    allow_work_before_payment = models.BooleanField(
        default=False, help_text="Office override: let work start before the invoice is fully paid (trusted clients only).")
    office_note = models.TextField(blank=True, help_text="Shown to the technician")
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, null=True, blank=True, related_name="field_jobs")
    quotation = models.ForeignKey("quotations.Quotation", on_delete=models.SET_NULL, null=True, blank=True, related_name="field_jobs")
    invoice = models.ForeignKey("invoices.Invoice", on_delete=models.PROTECT, null=True, blank=True, related_name="field_jobs")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    approved_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    completion_note = models.TextField(blank=True)
    completion_photo = models.ImageField(upload_to="network/jobs/", blank=True, validators=[validate_image_upload])
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    confirmed_at = models.DateTimeField(null=True, blank=True)

    # Dispatch and scheduling
    source = models.CharField(max_length=12, default="technician",
                              choices=[("technician", "Logged by technician"), ("office", "Assigned by office"),
                                       ("booking", "Customer booking"), ("plan", "Maintenance plan visit"),
                                       ("contract", "Contract visit"), ("callout", "Contract call-out")])
    contract_site = models.ForeignKey("care.ContractSite", on_delete=models.SET_NULL, null=True, blank=True, related_name="jobs")
    response_due_at = models.DateTimeField(null=True, blank=True, help_text="Contract call-outs: arrive by this time (SLA)")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    scheduled_for = models.DateTimeField(null=True, blank=True, db_index=True, help_text="Agreed visit time")
    started_at = models.DateTimeField(null=True, blank=True)

    # Customer approval and sign-off (through the job card link)
    customer_approved_at = models.DateTimeField(null=True, blank=True, help_text="Customer accepted the price")
    customer_signed_off_at = models.DateTimeField(null=True, blank=True, help_text="Customer confirmed the work is done")
    customer_signoff_name = models.CharField(max_length=120, blank=True)
    customer_signoff_note = models.TextField(blank=True)
    disputed_at = models.DateTimeField(null=True, blank=True, help_text="Customer reported a problem with the work")

    warranty_months = models.PositiveSmallIntegerField(
        default=0, validators=[MaxValueValidator(120)], help_text="Workmanship warranty from completion (0 = none)")
    repeat_of = models.ForeignKey("self", on_delete=models.SET_NULL, null=True, blank=True, related_name="repeats")
    promo_discount = models.DecimalField(
        help_text="Discount paid for by Kelhonic (referral reward or customer credit). It doesn't reduce the technician's payout.",
        **MONEY)
    # Site location (optional pin; otherwise the town centre is used for distance checks)
    site_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    site_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    # "On my way": live position shared with the customer until arrival. Only the latest point is kept.
    en_route_at = models.DateTimeField(null=True, blank=True)
    live_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    live_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    live_accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    live_updated_at = models.DateTimeField(null=True, blank=True)
    # Arrival check-in
    arrived_at = models.DateTimeField(null=True, blank=True)
    arrival_lat = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    arrival_lng = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    arrival_accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    arrival_distance_km = models.DecimalField(max_digits=7, decimal_places=2, null=True, blank=True,
                                              help_text="How far the check-in was from the site (or town centre)")
    arrival_method = models.CharField(max_length=8, blank=True, choices=[("gps", "Phone location"), ("none", "No location")])
    arrival_offline = models.BooleanField(default=False, help_text="Check-in saved on the phone without signal and sent later")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} — {self.customer_name}"

    @property
    def warranty_until(self):
        if not self.warranty_months or not self.completed_at:
            return None
        d = timezone.localtime(self.completed_at).date()
        month = d.month - 1 + self.warranty_months
        year, month = d.year + month // 12, month % 12 + 1
        import calendar
        return d.replace(year=year, month=month, day=min(d.day, calendar.monthrange(year, month)[1]))

    @property
    def under_warranty(self):
        w = self.warranty_until
        return bool(w and w >= timezone.localdate())

    @property
    def is_open(self):
        return self.status not in (self.Status.CONFIRMED, self.Status.REJECTED, self.Status.CANCELLED)

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(FieldJob, "JOB")
        super().save(*args, **kwargs)

    @property
    def proposed_total(self):
        return sum((i.quantity * i.unit_price for i in self.items.all()), Decimal("0"))

    @property
    def currency(self):
        return self.town.region.country.currency

    @property
    def site_point(self):
        """(lat, lng, is_pin) for distance checks: the site pin if set, else the town centre."""
        if self.site_lat is not None and self.site_lng is not None:
            return float(self.site_lat), float(self.site_lng), True
        if self.town_id:
            return float(self.town.latitude), float(self.town.longitude), False
        return None

    @property
    def arrival_ok(self):
        """True/False once checked in with GPS; None if no GPS check-in."""
        if self.arrival_method != "gps" or self.arrival_distance_km is None:
            return None
        pt = self.site_point
        limit = 1.5 if (pt and pt[2]) else 15.0
        return float(self.arrival_distance_km) <= limit

    @property
    def sla_met(self):
        """Call-outs only: True/False once arrived, None otherwise."""
        if not self.response_due_at or not (self.arrived_at or self.started_at):
            return None
        return (self.arrived_at or self.started_at) <= self.response_due_at

    @property
    def is_live(self):
        from django.utils import timezone
        return bool(self.en_route_at and not self.arrived_at and self.live_updated_at
                    and (timezone.now() - self.live_updated_at).total_seconds() < 900)

    @property
    def can_start_work(self):
        return self.status in (self.Status.PAID, self.Status.IN_PROGRESS, self.Status.COMPLETED, self.Status.CONFIRMED) or (
            self.status == self.Status.APPROVED and self.allow_work_before_payment)


class FieldJobItem(models.Model):
    job = models.ForeignKey(FieldJob, on_delete=models.CASCADE, related_name="items")
    description = models.CharField(max_length=300)
    quantity = models.DecimalField(max_digits=10, decimal_places=2, default=Decimal("1"),
                                   validators=[MinValueValidator(Decimal("0.01"))])
    unit = models.CharField(max_length=20, default="lot")
    unit_price = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    @property
    def line_total(self):
        return self.quantity * self.unit_price


class Payout(TimeStampedModel):
    """What Kelhonic owes a technician for a confirmed, paid job."""

    class Status(models.TextChoices):
        PENDING = "pending", "To be paid"
        PAID = "paid", "Paid to technician"
        CANCELLED = "cancelled", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    professional = models.ForeignKey(Professional, on_delete=models.PROTECT, related_name="payouts")
    job = models.OneToOneField(FieldJob, on_delete=models.PROTECT, related_name="payout")
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="+")
    job_amount = models.DecimalField(help_text="Pre-tax amount the customer paid", **MONEY)
    amount = models.DecimalField(**MONEY)
    basis = models.CharField(max_length=120, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    method = models.CharField(max_length=40, blank=True, help_text="e.g. M-Pesa, bank transfer")
    transaction_reference = models.CharField(max_length=100, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    # M-Pesa B2C (see apps/finance/mpesa.py)
    mpesa_status = models.CharField(max_length=10, blank=True, choices=[
        ("sent", "Sent to M-Pesa, waiting for the result"), ("failed", "M-Pesa payment failed")])
    mpesa_phone = models.CharField(max_length=20, blank=True)
    mpesa_conversation_id = models.CharField(max_length=100, blank=True, db_index=True)
    mpesa_originator_id = models.CharField(max_length=100, blank=True, db_index=True)
    mpesa_result = models.CharField(max_length=300, blank=True)
    mpesa_sent_at = models.DateTimeField(null=True, blank=True)
    mpesa_sent_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(Payout, "PYT")
        super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# Trust: reviews, receipt checks and reports
# ---------------------------------------------------------------------------
class Review(TimeStampedModel):
    """Only possible from a paid, completed job (the link is sent with the job's receipt)."""

    professional = models.ForeignKey(Professional, on_delete=models.CASCADE, related_name="reviews")
    job = models.OneToOneField(FieldJob, on_delete=models.CASCADE, related_name="review")
    rating = models.PositiveSmallIntegerField(validators=[MinValueValidator(1), MaxValueValidator(5)])
    comment = models.TextField(blank=True, max_length=1000)
    reviewer_name = models.CharField(max_length=80)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ["-created_at"]


class GoogleReviewClick(models.Model):
    """A customer opened our Google review link (counted, never filtered by rating)."""

    job = models.ForeignKey(FieldJob, on_delete=models.SET_NULL, null=True, blank=True, related_name="google_review_clicks")
    office = models.ForeignKey("core.Office", on_delete=models.SET_NULL, null=True, blank=True, related_name="google_review_clicks")
    source = models.CharField(max_length=20, default="email")   # email | thanks | jobcard
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class ReceiptCheck(models.Model):
    """Someone checked whether a Kelhonic receipt is genuine."""

    reference = models.CharField(max_length=60)
    amount = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    payment = models.ForeignKey("finance.Payment", on_delete=models.SET_NULL, null=True, blank=True, related_name="checks")
    genuine = models.BooleanField(default=False)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]


class PaymentReport(TimeStampedModel):
    """A customer reports being asked to pay a technician directly, or another payment concern."""

    class Status(models.TextChoices):
        NEW = "new", "New"
        INVESTIGATING = "investigating", "Investigating"
        RESOLVED = "resolved", "Resolved"

    reference = models.CharField(max_length=40, unique=True, editable=False)
    reporter_name = models.CharField(max_length=150)
    reporter_phone = models.CharField(max_length=30)
    technician_name = models.CharField(max_length=150, blank=True)
    professional = models.ForeignKey(Professional, on_delete=models.SET_NULL, null=True, blank=True, related_name="reports")
    amount_requested = models.CharField(max_length=60, blank=True)
    details = models.TextField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.NEW, db_index=True)
    office_notes = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(PaymentReport, "RPT")
        super().save(*args, **kwargs)


# ---------------------------------------------------------------------------
# Verification: skills and qualifications
# ---------------------------------------------------------------------------
class Skill(models.Model):
    name = models.CharField(max_length=80, unique=True)
    trade = models.CharField(max_length=12, choices=[("electrical", "Electrical"), ("plumbing", "Plumbing"), ("both", "Both")],
                             default="electrical")
    is_active = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


class Qualification(TimeStampedModel):
    """A licence, certificate or check the office has (or must) verify. Documents stay private."""

    class Kind(models.TextChoices):
        ID_CHECK = "id_check", "Identity checked"
        POLICE = "police", "Police clearance / good conduct"
        LICENCE = "licence", "Professional licence"
        CERTIFICATE = "certificate", "Trade certificate or diploma"
        TRAINING = "training", "Training / safety course"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for verification"
        VERIFIED = "verified", "Verified"
        REJECTED = "rejected", "Rejected"

    PUBLIC_LABELS = {"id_check": "ID checked", "police": "Background checked"}

    professional = models.ForeignKey(Professional, on_delete=models.CASCADE, related_name="qualifications")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    title = models.CharField(max_length=150, help_text="e.g. EPRA electrical contractor licence class C, NITA Grade I plumber")
    issuer = models.CharField(max_length=150, blank=True, help_text="e.g. EPRA, NCA, NITA, COREN, NABTEB")
    number = models.CharField("licence / certificate number", max_length=80, blank=True)
    issued_on = models.DateField(null=True, blank=True)
    expires_on = models.DateField(null=True, blank=True, help_text="Leave blank if it doesn't expire")
    document = models.FileField(upload_to=RandomFilename("network/qualifications"), storage=get_private_storage,
                                blank=True, validators=[validate_attachment_upload])
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    verified_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    verified_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=250, blank=True, help_text="Reason for rejection, or how it was checked")
    show_publicly = models.BooleanField(default=True, help_text="Show this as a badge on the public profile once verified")

    class Meta:
        ordering = ["kind", "-created_at"]

    def __str__(self):
        return f"{self.title} ({self.professional.display_name})"

    @property
    def is_expired(self):
        return bool(self.expires_on and self.expires_on < timezone.localdate())

    @property
    def expires_soon(self):
        return bool(self.expires_on and not self.is_expired and self.expires_on <= timezone.localdate() + timedelta(days=30))

    @property
    def public_label(self):
        if not self.show_publicly:
            return "Verified by Kelhonic"
        if self.kind in self.PUBLIC_LABELS:
            return self.PUBLIC_LABELS[self.kind]
        return f"{self.issuer} {self.get_kind_display().lower()}".strip() if self.issuer else self.title


# ---------------------------------------------------------------------------
# Job progress timeline
# ---------------------------------------------------------------------------
class JobUpdate(models.Model):
    class Kind(models.TextChoices):
        NOTE = "note", "Note"
        PROGRESS = "progress", "Progress update"
        PHOTO = "photo", "Photo"
        MATERIALS = "materials", "Materials"
        ISSUE = "issue", "Problem or delay"
        STATUS = "status", "Status change"
        CUSTOMER = "customer", "From the customer"

    job = models.ForeignKey(FieldJob, on_delete=models.CASCADE, related_name="updates")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    author_label = models.CharField(max_length=120, blank=True, help_text="Shown when there is no staff author (e.g. the customer)")
    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.PROGRESS)
    text = models.TextField(blank=True)
    photo = models.ImageField(upload_to="network/job-updates/", blank=True, validators=[validate_image_upload])
    visible_to_customer = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    recorded_offline = models.BooleanField(default=False, help_text="Saved on the technician's phone without signal and sent later")

    class Meta:
        ordering = ["created_at"]

    def __str__(self):
        return f"{self.job.reference}: {self.get_kind_display()}"

    @property
    def who(self):
        if self.author_label:
            return self.author_label
        if self.author:
            return self.author.get_full_name() or self.author.username
        return "Kelhonic"


# ---------------------------------------------------------------------------
# "Request a technician now": the customer asks, the nearest available technicians get an offer, the first to
# accept gets the job. See network/dispatch.py.
# ---------------------------------------------------------------------------
class JobRequest(TimeStampedModel):
    class Status(models.TextChoices):
        SCHEDULED = "scheduled", "Booked — technician chosen before the visit"
        SEARCHING = "searching", "Finding a technician"
        ACCEPTED = "accepted", "Technician on the way"
        NO_TECHNICIAN = "none", "No technician free — office to call"
        CANCELLED = "cancelled", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    token = models.CharField(max_length=48, unique=True, editable=False, help_text="Secret part of the customer's page address")
    service_type = models.CharField(max_length=20, choices=[("electrical", "Electrical"), ("plumbing", "Plumbing")])
    description = models.TextField("what's wrong")
    customer_name = models.CharField(max_length=150)
    customer_phone = models.CharField(max_length=30)
    customer_email = models.EmailField(blank=True)
    lat = models.DecimalField(max_digits=9, decimal_places=6)
    lng = models.DecimalField(max_digits=9, decimal_places=6)
    accuracy_m = models.PositiveIntegerField(null=True, blank=True)
    location_detail = models.CharField("estate, street or landmark", max_length=250)
    town = models.ForeignKey(Town, on_delete=models.PROTECT, related_name="job_requests", help_text="Nearest town on our map")
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SEARCHING, db_index=True)
    round = models.PositiveSmallIntegerField(default=0, help_text="How many rounds of offers have gone out")
    accepted_by = models.ForeignKey(Professional, on_delete=models.SET_NULL, null=True, blank=True, related_name="accepted_requests")
    accepted_at = models.DateTimeField(null=True, blank=True)
    field_job = models.OneToOneField(FieldJob, on_delete=models.SET_NULL, null=True, blank=True, related_name="job_request")
    closed_at = models.DateTimeField(null=True, blank=True)
    cancel_reason = models.CharField(max_length=250, blank=True)
    office_handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    office_handled_at = models.DateTimeField(null=True, blank=True)
    near_notified_at = models.DateTimeField(null=True, blank=True, help_text="'Almost there' alert sent to the customer")
    # Alerts on the customer's phone (web push), if they allowed them on the request page
    push_endpoint = models.URLField(max_length=600, blank=True)
    push_p256dh = models.CharField(max_length=200, blank=True)
    push_auth = models.CharField(max_length=100, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    # Upfront estimate and time-of-day rate, as shown to the customer before they confirmed
    price_guide = models.ForeignKey("network.PriceGuide", on_delete=models.SET_NULL, null=True, blank=True, related_name="requests")
    estimate_min = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    estimate_max = models.DecimalField(max_digits=14, decimal_places=2, null=True, blank=True)
    surcharge_label = models.CharField(max_length=80, blank=True)
    surcharge_percent = models.DecimalField(max_digits=5, decimal_places=2, default=Decimal("0"))
    # Book for later
    scheduled_for = models.DateTimeField(null=True, blank=True, db_index=True, help_text="Start of the booked time slot")
    slot_end = models.DateTimeField(null=True, blank=True)
    dispatch_at = models.DateTimeField(null=True, blank=True, db_index=True,
                                       help_text="When technicians are asked (the evening before, for bookings)")
    reminder_sent_at = models.DateTimeField(null=True, blank=True)
    # Rebook the same technician / referral
    preferred_professional = models.ForeignKey(Professional, on_delete=models.SET_NULL, null=True, blank=True, related_name="+",
                                               help_text="Customer asked for this technician again: asked first")
    referral_code = models.ForeignKey("network.ReferralCode", on_delete=models.SET_NULL, null=True, blank=True, related_name="uses")
    referral_discount = models.DecimalField(help_text="Welcome discount for a referred new customer", **MONEY)
    referral_rewarded_at = models.DateTimeField(null=True, blank=True, help_text="When the friend who referred them got their credit")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.reference} — {self.customer_name}"

    @property
    def is_booking(self):
        return self.scheduled_for is not None

    @property
    def currency(self):
        return self.town.region.country.currency

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(JobRequest, "RQ")
        if not self.token:
            import secrets
            self.token = secrets.token_urlsafe(24)
        super().save(*args, **kwargs)

    @property
    def point(self):
        return float(self.lat), float(self.lng)

    @property
    def profession_codes(self):
        return ("electrician", "both") if self.service_type == "electrical" else ("plumber", "both")

    def get_absolute_url(self):
        return reverse("network:request_status", args=[self.token])

    @property
    def is_open(self):
        return self.status in (self.Status.SEARCHING, self.Status.SCHEDULED)


class JobOffer(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for answer"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        EXPIRED = "expired", "No answer in time"
        WITHDRAWN = "withdrawn", "Taken by another technician"

    request = models.ForeignKey(JobRequest, on_delete=models.CASCADE, related_name="offers")
    professional = models.ForeignKey(Professional, on_delete=models.CASCADE, related_name="offers")
    round = models.PositiveSmallIntegerField()
    distance_km = models.DecimalField(max_digits=7, decimal_places=2)
    distance_from_live = models.BooleanField(default=False, help_text="Distance measured from the technician's phone, not their service area")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING, db_index=True)
    sent_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["round", "distance_km"]
        unique_together = [("request", "professional")]

    def __str__(self):
        return f"{self.request.reference} → {self.professional.display_name} ({self.status})"

    @property
    def seconds_left(self):
        return max(0, int((self.expires_at - timezone.now()).total_seconds()))


# ---------------------------------------------------------------------------
# Upfront prices and time-of-day rates (shown before the customer confirms)
# ---------------------------------------------------------------------------
class PriceGuide(models.Model):
    """A typical price range for a common job, e.g. 'Replace a socket: KSh 1,500 – 2,500'."""

    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.CASCADE, related_name="price_guides")
    service_type = models.CharField(max_length=20, choices=[("electrical", "Electrical"), ("plumbing", "Plumbing")])
    task = models.CharField(max_length=120, help_text="What the customer needs, e.g. 'Replace a socket or switch'")
    task_sw = models.CharField("task (Kiswahili)", max_length=120, blank=True)
    min_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    max_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    note = models.CharField(max_length=160, blank=True, help_text="e.g. 'Labour only; parts extra'")
    note_sw = models.CharField("note (Kiswahili)", max_length=160, blank=True)
    order = models.PositiveSmallIntegerField(default=0)
    is_published = models.BooleanField(default=False, help_text="Show on the website and the request form")

    class Meta:
        ordering = ["country", "service_type", "order", "task"]

    def __str__(self):
        return f"{self.task} ({self.country.code})"

    @property
    def currency(self):
        return self.country.currency

    @property
    def price_range(self):
        sym = self.currency.symbol if self.currency else ""
        if self.min_price == self.max_price:
            return f"{sym} {self.min_price:,.0f}"
        return f"{sym} {self.min_price:,.0f} – {self.max_price:,.0f}"

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.min_price is not None and self.max_price is not None and self.max_price < self.min_price:
            raise ValidationError({"max_price": "The highest price can't be lower than the lowest price."})


class RateRule(models.Model):
    """Extra charge at certain times, e.g. 'Night rate +30%' 20:00–06:00 or 'Sunday rate +20%'."""

    DAYS = [(0, "Mon"), (1, "Tue"), (2, "Wed"), (3, "Thu"), (4, "Fri"), (5, "Sat"), (6, "Sun")]
    name = models.CharField(max_length=60, help_text="Shown to customers, e.g. 'Night rate'")
    name_sw = models.CharField("name (Kiswahili)", max_length=60, blank=True)
    percent = models.DecimalField(max_digits=5, decimal_places=2,
                                  validators=[MinValueValidator(Decimal("1")), MaxValueValidator(Decimal("200"))],
                                  help_text="Added to the labour and materials total, e.g. 30 for +30%")
    days = models.CharField(max_length=20, default="0,1,2,3,4,5,6", help_text="Days it applies")
    start_time = models.TimeField(help_text="e.g. 20:00")
    end_time = models.TimeField(help_text="e.g. 06:00 (earlier than the start means it runs past midnight)")
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.CASCADE, null=True, blank=True,
                                related_name="rate_rules", help_text="Leave blank for all countries")
    is_active = models.BooleanField(default=False)

    class Meta:
        ordering = ["-percent", "name"]

    def __str__(self):
        return f"{self.name} +{Decimal(self.percent).normalize():f}%"

    @property
    def day_list(self):
        return [int(d) for d in self.days.split(",") if d.strip().isdigit()]

    @property
    def days_display(self):
        names = dict(self.DAYS)
        ds = self.day_list
        return "Every day" if len(ds) == 7 else ", ".join(names[d] for d in ds)

    @property
    def hours_display(self):
        return f"{self.start_time:%H:%M}–{self.end_time:%H:%M}"

    def applies(self, when):
        """True if a local datetime falls inside this rule. Overnight rules belong to the day they start."""
        t, day = when.time(), when.weekday()
        if self.start_time <= self.end_time:
            return day in self.day_list and self.start_time <= t < self.end_time
        if t >= self.start_time:
            return day in self.day_list
        return t < self.end_time and (day - 1) % 7 in self.day_list


# ---------------------------------------------------------------------------
# Chat between the customer and the technician (kept on the job, readable by the office)
# ---------------------------------------------------------------------------
class JobMessage(models.Model):
    class Sender(models.TextChoices):
        CUSTOMER = "customer", "Customer"
        TECHNICIAN = "technician", "Technician"
        OFFICE = "office", "Kelhonic office"

    job = models.ForeignKey(FieldJob, on_delete=models.CASCADE, related_name="messages")
    sender = models.CharField(max_length=12, choices=Sender.choices)
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    body = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    read_by_customer_at = models.DateTimeField(null=True, blank=True)
    read_by_technician_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["created_at", "id"]

    def __str__(self):
        return f"{self.job.reference}: {self.sender}"


# ---------------------------------------------------------------------------
# Refer a friend
# ---------------------------------------------------------------------------
class ReferralCode(models.Model):
    client = models.OneToOneField("clients.Client", on_delete=models.CASCADE, related_name="referral_code")
    code = models.CharField(max_length=12, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.code


class CustomerCredit(TimeStampedModel):
    """Money off a customer's next job: a referral reward. Used up when the next invoice is approved."""

    client = models.ForeignKey("clients.Client", on_delete=models.CASCADE, related_name="credits")
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, related_name="+")
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    reason = models.CharField(max_length=200)
    source_request = models.ForeignKey(JobRequest, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    used_on = models.ForeignKey(FieldJob, on_delete=models.SET_NULL, null=True, blank=True, related_name="credits_used")
    used_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]


# ---------------------------------------------------------------------------
# Phone sign-in codes for customers (client portal)
# ---------------------------------------------------------------------------
class PhoneLoginCode(models.Model):
    phone = models.CharField(max_length=20, db_index=True, help_text="International digits, e.g. 254712345678")
    code_hash = models.CharField(max_length=128)
    sent_via = models.CharField(max_length=8, choices=[("sms", "SMS"), ("email", "Email")])
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    used_at = models.DateTimeField(null=True, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
