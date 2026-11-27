"""
Employee records. Sensitive fields (emergency contact, documents, licence
details) are only shown to roles with MANAGE_EMPLOYEES — see the views.
"""
import uuid

from django.conf import settings
from django.db import models
from django.utils import timezone

from apps.core.models import SoftDeleteModel, TimeStampedModel
from apps.core.storage import RandomFilename, get_private_storage
from apps.core.utils import generate_reference
from apps.core.validators import validate_attachment_upload, validate_image_upload


class Department(TimeStampedModel):
    name = models.CharField(max_length=100, unique=True)
    code = models.SlugField(max_length=30, unique=True)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class EmployeeQuerySet(models.QuerySet):
    def active(self):
        return self.filter(is_archived=False, employment_status=Employee.Status.ACTIVE)


class Employee(TimeStampedModel, SoftDeleteModel):
    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        PROBATION = "probation", "On probation"
        ON_LEAVE = "on_leave", "On leave"
        SUSPENDED = "suspended", "Suspended"
        EXITED = "exited", "Exited"

    class EmploymentType(models.TextChoices):
        PERMANENT = "permanent", "Permanent"
        CONTRACT = "contract", "Contract"
        CASUAL = "casual", "Casual"
        INTERN = "intern", "Intern / attachment"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    employee_number = models.CharField(max_length=40, unique=True, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="employee",
        help_text="Link to a dashboard login, if this person has one.",
    )
    full_name = models.CharField(max_length=150)
    email = models.EmailField(blank=True)
    phone = models.CharField(max_length=30)
    department = models.ForeignKey(Department, on_delete=models.PROTECT, related_name="employees")
    position = models.CharField(max_length=120)
    country = models.ForeignKey("core.CountryConfiguration", on_delete=models.PROTECT, related_name="employees")
    work_location = models.CharField(max_length=150)
    employment_date = models.DateField()
    employment_type = models.CharField(max_length=20, choices=EmploymentType.choices, default=EmploymentType.PERMANENT)
    employment_status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE, db_index=True)
    qualifications = models.TextField(blank=True, help_text="One per line")
    licences = models.TextField(blank=True, help_text="Licence name and number, one per line")
    licence_expiry = models.DateField(null=True, blank=True, help_text="Earliest licence expiry date")
    emergency_contact_name = models.CharField(max_length=150, blank=True)
    emergency_contact_phone = models.CharField(max_length=30, blank=True)
    emergency_contact_relationship = models.CharField(max_length=60, blank=True)
    photo = models.ImageField(upload_to=RandomFilename("employees/photos"), blank=True, validators=[validate_image_upload])
    notes = models.TextField(blank=True)

    objects = EmployeeQuerySet.as_manager()

    class Meta:
        ordering = ["full_name"]
        indexes = [models.Index(fields=["department", "country", "employment_status"])]

    def __str__(self):
        return f"{self.full_name} ({self.position})"

    def save(self, *args, **kwargs):
        if not self.employee_number:
            self.employee_number = generate_reference(Employee, "EMP", field="employee_number")
        super().save(*args, **kwargs)

    @property
    def licence_days_left(self):
        if not self.licence_expiry:
            return None
        return (self.licence_expiry - timezone.localdate()).days


class EmployeeDocument(TimeStampedModel):
    employee = models.ForeignKey(Employee, on_delete=models.CASCADE, related_name="documents")
    title = models.CharField(max_length=150)
    file = models.FileField(upload_to=RandomFilename("employees/docs"), storage=get_private_storage,
                            validators=[validate_attachment_upload])
    original_name = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.title
