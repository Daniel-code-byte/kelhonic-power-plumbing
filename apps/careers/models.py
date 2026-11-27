import uuid

from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.core.storage import RandomFilename, get_private_storage
from apps.core.utils import generate_reference, split_lines
from apps.core.validators import validate_document_upload
from apps.enquiries.models import CountryChoice


class JobVacancyQuerySet(models.QuerySet):
    def open(self):
        today = timezone.localdate()
        return self.filter(is_published=True, is_archived=False).filter(
            models.Q(deadline__isnull=True) | models.Q(deadline__gte=today)
        )


class JobVacancy(TimeStampedModel, SoftDeleteModel):
    class EmploymentType(models.TextChoices):
        FULL_TIME = "full_time", "Full-time"
        PART_TIME = "part_time", "Part-time"
        CONTRACT = "contract", "Contract"
        INTERNSHIP = "internship", "Internship"
        ATTACHMENT = "attachment", "Industrial attachment"

    title = models.CharField(max_length=150)
    slug = models.SlugField(max_length=170, unique=True)
    department = models.CharField(max_length=100, blank=True)
    employment_type = models.CharField(max_length=20, choices=EmploymentType.choices, default=EmploymentType.FULL_TIME)
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="vacancies")
    work_location = models.CharField(max_length=150)
    summary = models.CharField(max_length=300)
    description = models.TextField()
    responsibilities = models.TextField(blank=True, help_text="One per line")
    requirements = models.TextField(blank=True, help_text="One per line")
    deadline = models.DateField(null=True, blank=True)
    is_published = models.BooleanField(default=False)

    objects = JobVacancyQuerySet.as_manager()

    def delete(self, *args, **kwargs):
        result = super().delete(*args, **kwargs)
        from django.core.cache import cache
        cache.delete("core.has_vacancies")
        return result

    class Meta:
        ordering = ["deadline", "-created_at"]
        verbose_name_plural = "job vacancies"

    def __str__(self):
        return self.title

    def save(self, *args, **kwargs):
        if not self.slug:
            base = slugify(self.title)[:150] or "vacancy"
            slug, n = base, 2
            while JobVacancy.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        super().save(*args, **kwargs)
        from django.core.cache import cache
        cache.delete("core.has_vacancies")   # show/hide the Careers link straight away

    def get_absolute_url(self):
        return reverse("careers:detail", args=[self.slug])

    @property
    def is_open(self):
        return self.is_published and not self.is_archived and (
            self.deadline is None or self.deadline >= timezone.localdate()
        )

    @property
    def responsibilities_list(self):
        return split_lines(self.responsibilities)

    @property
    def requirements_list(self):
        return split_lines(self.requirements)


class JobApplication(TimeStampedModel, SoftDeleteModel):
    class Status(models.TextChoices):
        RECEIVED = "received", "Received"
        UNDER_REVIEW = "under_review", "Under Review"
        SHORTLISTED = "shortlisted", "Shortlisted"
        INTERVIEW = "interview", "Interview"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField(max_length=40, unique=True, editable=False)
    vacancy = models.ForeignKey(JobVacancy, on_delete=models.PROTECT, related_name="applications")
    full_name = models.CharField(max_length=150)
    email = models.EmailField()
    phone = models.CharField(max_length=30)
    country = models.CharField(max_length=2, choices=CountryChoice.choices)
    professional_experience = models.TextField()
    qualifications = models.TextField()
    cv = models.FileField(
        upload_to=RandomFilename("careers/cv"), storage=get_private_storage, validators=[validate_document_upload]
    )
    cv_original_name = models.CharField(max_length=255, blank=True)
    cover_letter = models.TextField(blank=True)
    consent_given = models.BooleanField(default=False)
    consent_at = models.DateTimeField(null=True, blank=True)

    status = models.CharField(max_length=20, choices=Status.choices, default=Status.RECEIVED, db_index=True)
    interview_notes = models.TextField(blank=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="reviewed_applications"
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["vacancy", "email"], condition=models.Q(is_archived=False), name="uniq_active_application"
            )
        ]

    def __str__(self):
        return f"{self.reference} — {self.full_name}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(JobApplication, "APP")
        super().save(*args, **kwargs)
