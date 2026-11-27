"""
Core shared models: abstract bases, multi-country configuration and the
editable site-wide settings record.
"""
from decimal import Decimal
from datetime import time

from django.core.cache import cache
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models

from .validators import validate_image_upload


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class SoftDeleteQuerySet(models.QuerySet):
    def alive(self):
        return self.filter(is_archived=False)


class SoftDeleteModel(models.Model):
    """Archive instead of hard-deleting important business records."""

    is_archived = models.BooleanField(default=False, db_index=True)
    archived_at = models.DateTimeField(null=True, blank=True)

    objects = SoftDeleteQuerySet.as_manager()

    class Meta:
        abstract = True


# ---------------------------------------------------------------------------
# Multi-country configuration
# ---------------------------------------------------------------------------
class CurrencyConfiguration(TimeStampedModel):
    code = models.CharField(max_length=3, unique=True, help_text="ISO 4217 code, e.g. KES")
    name = models.CharField(max_length=60)
    symbol = models.CharField(max_length=8)
    decimal_places = models.PositiveSmallIntegerField(default=2)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["code"]
        verbose_name = "currency"
        verbose_name_plural = "currencies"

    def __str__(self):
        return f"{self.code} ({self.symbol})"


class CountryConfigurationQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class CountryConfiguration(TimeStampedModel):
    """
    Per-country business configuration. Tax rates are deliberately NOT
    hardcoded: authorised administrators set them here.
    """

    code = models.CharField(max_length=2, unique=True, help_text="ISO 3166-1 alpha-2, e.g. KE")
    name = models.CharField(max_length=80)
    currency = models.ForeignKey(CurrencyConfiguration, on_delete=models.PROTECT, related_name="countries")
    region_label = models.CharField(
        max_length=30, default="County / State", help_text="e.g. 'County' for Kenya, 'State' for Nigeria"
    )
    tax_label = models.CharField(max_length=30, default="VAT")
    default_tax_rate = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
        validators=[MinValueValidator(Decimal("0")), MaxValueValidator(Decimal("100"))],
        help_text="Percentage. Must be set by an authorised administrator.",
    )
    # Country-specific contact information (left blank until official)
    office_label = models.CharField(max_length=80, blank=True, help_text="e.g. 'Kenya Headquarters'")
    office_established = models.BooleanField(
        default=False, help_text="Only show the office address publicly once officially established."
    )
    address = models.TextField(blank=True)
    phone = models.CharField(max_length=30, blank=True)
    phone_secondary = models.CharField("second phone", max_length=30, blank=True)
    email = models.EmailField(blank=True)
    whatsapp = models.CharField(max_length=30, blank=True, help_text="International format, digits only, e.g. 2547XXXXXXXX")
    operating_hours = models.TextField(blank=True, help_text="One line per entry, e.g. 'Mon–Fri: 8:00–17:00'")
    map_embed_url = models.URLField(blank=True, help_text="Optional Google Maps embed URL")
    display_order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    objects = CountryConfigurationQuerySet.as_manager()

    class Meta:
        ordering = ["display_order", "name"]
        verbose_name = "country configuration"

    def __str__(self):
        return self.name

    @property
    def operating_hours_list(self):
        return [line.strip() for line in self.operating_hours.splitlines() if line.strip()]

    @property
    def has_public_contact(self):
        return bool(self.phone or self.email or (self.office_established and self.address))


# ---------------------------------------------------------------------------
# Website-wide editable settings (singleton)
# ---------------------------------------------------------------------------
class WebsiteSetting(TimeStampedModel):
    CACHE_KEY = "core.website_setting"

    # Identity
    company_name = models.CharField(max_length=150, default="Kelhonic Power & Plumbing Solutions Limited")
    short_name = models.CharField(max_length=60, default="Kelhonic Power & Plumbing")
    parent_company = models.CharField(max_length=150, default="Kelhonic Technology Company")
    parent_company_url = models.URLField(blank=True)
    motto = models.CharField(max_length=150, default="Powering Progress. Building Reliability.")
    slogan = models.CharField(max_length=150, default="Reliable Power. Dependable Plumbing.")
    logo = models.ImageField(upload_to="branding/", blank=True, validators=[validate_image_upload])
    logo_light = models.ImageField(
        upload_to="branding/", blank=True, validators=[validate_image_upload],
        help_text="Light/white version for dark backgrounds",
    )
    favicon = models.ImageField(upload_to="branding/", blank=True, validators=[validate_image_upload])

    # Homepage
    hero_heading = models.CharField(max_length=150, default="Reliable Power. Dependable Plumbing.")
    hero_subheading = models.TextField(
        default=(
            "Professional electrical installations, power solutions and plumbing services for "
            "residential, commercial, industrial and institutional projects across Kenya and Nigeria."
        )
    )
    hero_image = models.ImageField(upload_to="website/hero/", blank=True, validators=[validate_image_upload])
    intro_heading = models.CharField(max_length=150, default="Electrical and plumbing expertise, under one accountable team")
    intro_text = models.TextField(blank=True)
    intro_image = models.ImageField(upload_to="website/", blank=True, validators=[validate_image_upload])
    cta_heading = models.CharField(max_length=150, default="Planning an Electrical or Plumbing Project?")
    cta_text = models.TextField(
        default="Tell us about your site and requirements. Our team will review your enquiry and get in touch to discuss the next steps."
    )

    # About Us
    about_overview = models.TextField(blank=True)
    about_background = models.TextField(blank=True)
    mission = models.TextField(blank=True)
    vision = models.TextField(blank=True)

    # Kiswahili versions (optional; English is shown when left blank)
    slogan_sw = models.CharField("Slogan (Kiswahili)", max_length=150, blank=True)
    motto_sw = models.CharField("Motto (Kiswahili)", max_length=150, blank=True)
    hero_heading_sw = models.CharField("Hero heading (Kiswahili)", max_length=150, blank=True)
    hero_subheading_sw = models.TextField("Hero subheading (Kiswahili)", blank=True)
    intro_heading_sw = models.CharField("Intro heading (Kiswahili)", max_length=150, blank=True)
    intro_text_sw = models.TextField("Intro text (Kiswahili)", blank=True)
    mission_sw = models.TextField("Mission (Kiswahili)", blank=True)
    vision_sw = models.TextField("Vision (Kiswahili)", blank=True)
    expansion_vision_sw = models.TextField("Expansion vision (Kiswahili)", blank=True)
    cta_heading_sw = models.CharField("Call-to-action heading (Kiswahili)", max_length=150, blank=True)
    cta_text_sw = models.TextField("Call-to-action text (Kiswahili)", blank=True)
    about_overview_sw = models.TextField("Company overview (Kiswahili)", blank=True)
    about_background_sw = models.TextField("Background (Kiswahili)", blank=True)
    business_approach_sw = models.TextField("Business approach (Kiswahili)", blank=True)
    quality_assurance_sw = models.TextField("Quality assurance (Kiswahili)", blank=True)
    health_safety_sw = models.TextField("Health and safety (Kiswahili)", blank=True)
    business_approach = models.TextField(blank=True)
    quality_assurance = models.TextField(blank=True)
    health_safety = models.TextField(blank=True)
    expansion_vision = models.TextField(blank=True)
    about_image = models.ImageField(upload_to="website/", blank=True, validators=[validate_image_upload])

    # Global contact (country-specific details live on CountryConfiguration)
    primary_email = models.EmailField(blank=True, help_text="General enquiries address")
    support_email = models.EmailField(blank=True, help_text="Client support address")
    primary_phone = models.CharField(max_length=30, blank=True)
    secondary_phone = models.CharField(max_length=30, blank=True)
    whatsapp_number = models.CharField(max_length=30, blank=True, help_text="International format, digits only")

    # Social
    facebook_url = models.URLField(blank=True)
    linkedin_url = models.URLField(blank=True)
    x_url = models.URLField(blank=True, verbose_name="X (Twitter) URL")
    instagram_url = models.URLField(blank=True)
    youtube_url = models.URLField(blank=True)
    tiktok_url = models.URLField(blank=True)

    footer_text = models.TextField(blank=True)

    # Official registration details — blank until supplied by the company.
    registration_number = models.CharField(max_length=60, blank=True)
    kra_pin = models.CharField("KRA PIN", max_length=20, blank=True, help_text="Shown in the company details on the contact page.")

    # Internal
    notification_emails = models.TextField(
        blank=True, help_text="Comma-separated addresses that receive new enquiry / application alerts."
    )
    receipt_copy_emails = models.TextField(
        blank=True, help_text="Comma-separated addresses that get a copy of every receipt issued. Leave blank to use the alert addresses above."
    )

    # Technician network
    availability_expiry_hours = models.PositiveSmallIntegerField(
        default=4, validators=[MinValueValidator(1), MaxValueValidator(72)],
        help_text="A technician's Available or Busy status turns to Offline after this many hours unless they confirm it again.",
    )
    max_search_radius_km = models.PositiveSmallIntegerField(
        default=50, validators=[MinValueValidator(5), MaxValueValidator(500)],
        help_text="Largest distance customers can search on Find a Technician.",
    )

    default_warranty_months = models.PositiveSmallIntegerField(
        default=6, validators=[MaxValueValidator(120)],
        help_text="Workmanship warranty given on field jobs unless the office sets another period when approving.")

    # Call desk
    callback_open_time = models.TimeField(default=time(8, 0), help_text="When the call desk starts calling customers (Kenya time).")
    callback_close_time = models.TimeField(default=time(17, 0), help_text="When the call desk stops calling customers (Kenya time).")
    callback_days = models.CharField(
        max_length=10, default="mon_sat",
        choices=[("mon_fri", "Monday to Friday"), ("mon_sat", "Monday to Saturday"), ("every_day", "Every day")],
        help_text="Days the call desk works.")
    callback_target_minutes = models.PositiveSmallIntegerField(
        default=60, validators=[MinValueValidator(5), MaxValueValidator(480)],
        help_text="Aim to call customers back within this many minutes of working time. Faults and complaints get 30 minutes.")

    class Meta:
        verbose_name = "website settings"
        verbose_name_plural = "website settings"

    def __str__(self):
        return "Website settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)
        cache.delete(self.CACHE_KEY)

    def delete(self, *args, **kwargs):  # singleton: never delete
        return

    @classmethod
    def load(cls):
        obj = cache.get(cls.CACHE_KEY)
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
            cache.set(cls.CACHE_KEY, obj, 300)
        return obj

    @property
    def notification_email_list(self):
        return [e.strip() for e in self.notification_emails.split(",") if e.strip()]

    @property
    def receipt_copy_list(self):
        own = [e.strip() for e in self.receipt_copy_emails.split(",") if e.strip()]
        return own or self.notification_email_list or [e for e in (self.primary_email,) if e]

    @property
    def social_links(self):
        links = [
            ("LinkedIn", self.linkedin_url, "linkedin"),
            ("Facebook", self.facebook_url, "facebook"),
            ("X", self.x_url, "twitter-x"),
            ("Instagram", self.instagram_url, "instagram"),
            ("YouTube", self.youtube_url, "youtube"),
            ("TikTok", self.tiktok_url, "tiktok"),
        ]
        return [{"name": n, "url": u, "icon": i} for n, u, i in links if u]


class CoreValue(TimeStampedModel):
    title = models.CharField(max_length=80)
    description = models.TextField(blank=True)
    title_sw = models.CharField("Title (Kiswahili)", max_length=80, blank=True)
    description_sw = models.TextField("Description (Kiswahili)", blank=True)
    icon = models.CharField(max_length=50, default="check2-circle", help_text="Bootstrap Icons name, without 'bi-'")
    order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.title


class Office(TimeStampedModel):
    """A physical office: the head office and any branches. Shown on About, Contact and the footer."""

    class Kind(models.TextChoices):
        HEADQUARTERS = "hq", "Head office"
        BRANCH = "branch", "Branch"

    name = models.CharField(max_length=120, help_text="e.g. Nairobi head office, Maralal branch")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.BRANCH)
    country = models.ForeignKey(CountryConfiguration, on_delete=models.PROTECT, related_name="offices")
    town = models.CharField(max_length=80, help_text="e.g. Nairobi, Maralal")
    address = models.TextField(blank=True, help_text="Street, building and landmarks. One line per row.")
    phone = models.CharField(max_length=30, blank=True)
    phone_secondary = models.CharField("second phone", max_length=30, blank=True)
    email = models.EmailField(blank=True)
    operating_hours = models.TextField(blank=True, help_text="One line per entry, e.g. 'Mon–Fri: 8:00–17:00'")
    map_embed_url = models.URLField(blank=True, help_text="Google Maps → Share → Embed a map → copy the src link")
    google_review_url = models.URLField(
        "Google review link", blank=True,
        help_text="Google Business Profile → Ask for reviews → copy the link (e.g. https://g.page/r/…/review). "
                  "Customers of jobs near this office get this link.")
    photo = models.ImageField(upload_to="offices/", blank=True, validators=[validate_image_upload],
                              help_text="Optional: a photo of the office or building front.")
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True,
                                   help_text="Shows the office on the website map. Click the map in the dashboard to set it.")
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)
    directions_query = models.CharField(max_length=200, blank=True,
                                        help_text="What to search for in Google Maps directions, e.g. 'Stabex petrol station Maralal'")
    display_order = models.PositiveSmallIntegerField(default=0)
    is_published = models.BooleanField(default=True)

    class Meta:
        ordering = ["display_order", "kind", "name"]

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"

    @property
    def is_hq(self):
        return self.kind == self.Kind.HEADQUARTERS

    @property
    def operating_hours_list(self):
        return [h.strip() for h in self.operating_hours.splitlines() if h.strip()]

    @property
    def directions_url(self):
        from urllib.parse import quote_plus
        q = self.directions_query or ", ".join(x for x in [self.address.replace("\n", ", "), self.town, self.country.name] if x)
        return f"https://www.google.com/maps/search/?api=1&query={quote_plus(q)}"
