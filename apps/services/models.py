"""
Service catalogue. The four ServiceCategory records ARE the company's
service lines and drive /services/<slug>/ pages. Service rows are the
individual offerings listed under each line.

Business scope is fixed: electrical, power & energy, plumbing, drainage &
sanitary. The `line` field enforces that only these four lines can exist.
"""
from django.core.cache import cache
from django.db import models
from django.urls import reverse
from django.utils.text import slugify

from apps.core.models import TimeStampedModel
from apps.core.utils import split_lines
from apps.core.validators import validate_image_upload


class ServiceCategoryQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_active=True)


class ServiceCategory(TimeStampedModel):
    class Line(models.TextChoices):
        ELECTRICAL = "electrical", "Electrical Installation & Maintenance"
        POWER = "power", "Power & Energy Solutions"
        PLUMBING = "plumbing", "Plumbing Installation & Repairs"
        DRAINAGE = "drainage", "Drainage & Sanitary Installations"

    line = models.CharField(max_length=20, choices=Line.choices, unique=True)
    name = models.CharField(max_length=120)
    short_title = models.CharField(max_length=40, help_text="Short label for menus, e.g. 'Electrical'")
    slug = models.SlugField(max_length=140, unique=True)
    tagline = models.CharField(max_length=200, blank=True)
    short_description = models.TextField(help_text="Shown on cards and listings")
    description = models.TextField(help_text="Detailed description on the service page")

    # Kiswahili versions (optional; English is shown when left blank)
    name_sw = models.CharField("Name (Kiswahili)", max_length=120, blank=True)
    short_title_sw = models.CharField("Short title (Kiswahili)", max_length=40, blank=True)
    tagline_sw = models.CharField("Tagline (Kiswahili)", max_length=200, blank=True)
    short_description_sw = models.TextField("Short description (Kiswahili)", blank=True)
    description_sw = models.TextField("Description (Kiswahili)", blank=True)
    scope_of_work = models.TextField(blank=True, help_text="One item per line")
    benefits = models.TextField(blank=True, help_text="One item per line")
    applications = models.TextField(blank=True, help_text="Common project applications, one per line")
    icon = models.CharField(max_length=50, default="lightning-charge", help_text="Bootstrap Icons name")
    image = models.ImageField(upload_to="services/", blank=True, validators=[validate_image_upload])
    image_alt = models.CharField(max_length=150, blank=True)
    meta_description = models.CharField(max_length=160, blank=True)
    order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    objects = ServiceCategoryQuerySet.as_manager()

    class Meta:
        ordering = ["order", "id"]
        verbose_name = "service line"
        verbose_name_plural = "service lines"

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = slugify(self.name)
        super().save(*args, **kwargs)
        cache.delete("core.nav_services")

    def get_absolute_url(self):
        return reverse("services:detail", args=[self.slug])

    @property
    def scope_list(self):
        return split_lines(self.scope_of_work)

    @property
    def benefits_list(self):
        return split_lines(self.benefits)

    @property
    def applications_list(self):
        return split_lines(self.applications)


class Service(TimeStampedModel):
    category = models.ForeignKey(ServiceCategory, on_delete=models.CASCADE, related_name="services")
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    order = models.PositiveSmallIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["category__order", "order", "id"]
        constraints = [models.UniqueConstraint(fields=["category", "name"], name="uniq_service_per_category")]

    def __str__(self):
        return self.name
