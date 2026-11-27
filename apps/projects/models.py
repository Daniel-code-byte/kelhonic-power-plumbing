"""
Projects: one model serves both operations (dashboard) and the public
portfolio. Only projects with is_public=True AND not archived appear on the
website; internal notes, budgets and team details never do.
"""
import uuid
from decimal import Decimal

from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.urls import reverse
from django.utils import timezone
from django.utils.text import slugify

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.core.storage import RandomFilename, get_private_storage
from apps.core.utils import generate_reference
from apps.core.validators import validate_attachment_upload, validate_image_upload


class ProjectQuerySet(models.QuerySet):
    def public(self):
        qs = self.filter(is_public=True, is_archived=False)
        if not settings.DEBUG:
            qs = qs.filter(is_sample=False)
        return qs.select_related("category", "country").order_by("-is_featured", "-completion_date", "-created_at")

    def featured(self):
        return self.public().filter(is_featured=True)

    def visible_to(self, user):
        """Projects a dashboard user may see: all, or only those they manage / are assigned to."""
        from apps.accounts.permissions import Perm, has_perm

        qs = self.filter(is_archived=False)
        if has_perm(user, Perm.VIEW_PROJECTS):
            return qs
        if has_perm(user, Perm.VIEW_ASSIGNED_PROJECTS):
            return qs.filter(models.Q(project_manager=user) | models.Q(assignments__employee__user=user)).distinct()
        return qs.none()


class Project(TimeStampedModel, SoftDeleteModel):
    class Status(models.TextChoices):
        PLANNING = "planning", "Planning"
        AWAITING_APPROVAL = "awaiting_approval", "Awaiting Approval"
        AWAITING_MATERIALS = "awaiting_materials", "Awaiting Materials"
        IN_PROGRESS = "in_progress", "In Progress"
        ON_HOLD = "on_hold", "On Hold"
        UNDER_INSPECTION = "under_inspection", "Under Inspection"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    reference = models.CharField("project ID", max_length=40, unique=True, editable=False)
    title = models.CharField(max_length=200)
    slug = models.SlugField(max_length=220, unique=True)
    category = models.ForeignKey("services.ServiceCategory", on_delete=models.PROTECT, related_name="projects")
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="projects")
    location = models.CharField(max_length=200)
    latitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True,
                                   help_text="Optional: shows the project on the website map. Click the map in the dashboard to set it.")
    longitude = models.DecimalField(max_digits=9, decimal_places=6, null=True, blank=True)

    # Operations
    client = models.ForeignKey("clients.Client", on_delete=models.PROTECT, null=True, blank=True, related_name="projects")
    enquiry = models.ForeignKey("enquiries.Enquiry", on_delete=models.SET_NULL, null=True, blank=True, related_name="projects")
    quotation = models.ForeignKey("quotations.Quotation", on_delete=models.SET_NULL, null=True, blank=True, related_name="projects")
    project_manager = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="managed_projects"
    )
    start_date = models.DateField(null=True, blank=True)
    expected_completion_date = models.DateField(null=True, blank=True)
    completion_date = models.DateField("actual completion date", null=True, blank=True)
    currency = models.ForeignKey("core.CurrencyConfiguration", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    budget = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True,
                                 validators=[MinValueValidator(Decimal("0"))])
    contract_value = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True,
                                         validators=[MinValueValidator(Decimal("0"))])
    progress = models.PositiveSmallIntegerField(default=0, validators=[MaxValueValidator(100)])
    internal_notes = models.TextField(blank=True, help_text="Internal only — never shown to clients or the public")

    # Public portfolio
    client_name = models.CharField("client name for portfolio", max_length=200, blank=True)
    show_client_name = models.BooleanField(default=False, help_text="Only tick if the client has approved being named publicly.")
    summary = models.CharField(max_length=300, blank=True)
    description = models.TextField()
    cover_image = models.ImageField(upload_to="projects/covers/", blank=True, validators=[validate_image_upload])
    status = models.CharField(max_length=30, choices=Status.choices, default=Status.PLANNING, db_index=True)
    is_featured = models.BooleanField(default=False, db_index=True)
    is_public = models.BooleanField(default=False, db_index=True, help_text="Approved for display on the public website.")
    is_sample = models.BooleanField(default=False, editable=False)

    objects = ProjectQuerySet.as_manager()

    class Meta:
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["is_public", "is_archived", "category", "country"]),
            models.Index(fields=["status", "expected_completion_date"]),
        ]
        constraints = [models.CheckConstraint(condition=models.Q(progress__lte=100), name="project_progress_max_100")]

    def __str__(self):
        return f"{self.reference} — {self.title}"

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = generate_reference(Project, "PRJ")
        if not self.slug:
            base = slugify(self.title)[:200] or "project"
            slug, n = base, 2
            while Project.objects.filter(slug=slug).exclude(pk=self.pk).exists():
                slug, n = f"{base}-{n}", n + 1
            self.slug = slug
        if self.country_id and not self.currency_id:
            self.currency_id = self.country.currency_id
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse("projects:detail", args=[self.slug])

    @property
    def public_client_name(self):
        return self.client_name if self.show_client_name else ""

    @property
    def display_image(self):
        if self.cover_image:
            return self.cover_image
        first = self.images.filter(is_public=True).first()
        return first.image if first else None

    @property
    def is_overdue(self):
        return (self.expected_completion_date and self.status not in (self.Status.COMPLETED, self.Status.CANCELLED)
                and self.expected_completion_date < timezone.localdate())


class ProjectImage(TimeStampedModel):
    class Kind(models.TextChoices):
        PROGRESS = "progress", "Progress photo"
        COMPLETION = "completion", "Completion photo"
        PORTFOLIO = "portfolio", "Portfolio photo"
        BEFORE = "before", "Before (for the before/after slider)"
        AFTER = "after", "After (for the before/after slider)"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="images")
    image = models.ImageField(upload_to="projects/gallery/", validators=[validate_image_upload])
    caption = models.CharField(max_length=200, blank=True)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.PORTFOLIO)
    is_public = models.BooleanField(default=False, help_text="Show in the public portfolio gallery")
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "id"]

    def __str__(self):
        return self.caption or f"Image for {self.project}"


class ProjectAssignment(TimeStampedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="assignments")
    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="assignments")
    role_on_project = models.CharField(max_length=100, blank=True, help_text="e.g. Lead electrician")
    assigned_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["employee__full_name"]
        constraints = [models.UniqueConstraint(fields=["project", "employee"], name="uniq_project_employee")]

    def __str__(self):
        return f"{self.employee} on {self.project.reference}"


class ProjectMilestone(TimeStampedModel):
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="milestones")
    title = models.CharField(max_length=200)
    due_date = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    client_visible = models.BooleanField(default=True)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "due_date", "id"]

    def __str__(self):
        return self.title

    @property
    def is_done(self):
        return self.completed_at is not None


class ProjectUpdate(TimeStampedModel):
    """Progress updates, work reports and technical notes."""

    class Kind(models.TextChoices):
        PROGRESS = "progress", "Progress update"
        WORK_REPORT = "work_report", "Work report"
        TECHNICAL_NOTE = "technical_note", "Technical note"
        STATUS = "status", "Status change"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="updates")
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.PROGRESS)
    body = models.TextField()
    progress = models.PositiveSmallIntegerField(null=True, blank=True, validators=[MaxValueValidator(100)])
    client_visible = models.BooleanField(default=False, help_text="Share this update with the client in the portal")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.get_kind_display()} on {self.project.reference}"


class ProjectDocument(TimeStampedModel):
    class Kind(models.TextChoices):
        CONTRACT = "contract", "Contract"
        DRAWING = "drawing", "Drawing / design"
        PROGRESS_REPORT = "progress_report", "Progress report"
        CERTIFICATE = "certificate", "Test / completion certificate"
        OTHER = "other", "Other"

    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name="documents")
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.OTHER)
    file = models.FileField(upload_to=RandomFilename("projects/docs"), storage=get_private_storage,
                            validators=[validate_attachment_upload])
    original_name = models.CharField(max_length=255, blank=True)
    client_visible = models.BooleanField(default=False)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title
