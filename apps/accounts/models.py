"""
Custom user model and business roles.

Created before the first migration so the platform never has to migrate
off django.contrib.auth.User. Role-based permissions are enforced in the
backend (see apps.accounts.permissions); hiding menu items is cosmetic only.
"""
import uuid

from django.contrib.auth.models import AbstractUser, UserManager
from django.db import models

from apps.core.models import TimeStampedModel


class Role(TimeStampedModel):
    SUPER_ADMIN = "super_admin"
    MANAGING_DIRECTOR = "managing_director"
    OPERATIONS_MANAGER = "operations_manager"
    ELECTRICAL = "electrical"
    PLUMBING = "plumbing"
    SALES = "sales"
    FINANCE = "finance"
    HR = "hr"

    CODE_CHOICES = [
        (SUPER_ADMIN, "Super Admin"),
        (MANAGING_DIRECTOR, "Managing Director"),
        (OPERATIONS_MANAGER, "Operations Manager"),
        (ELECTRICAL, "Electrical Department"),
        (PLUMBING, "Plumbing Department"),
        (SALES, "Sales & Business Development"),
        (FINANCE, "Finance & Accounts"),
        (HR, "HR & Administration"),
    ]

    code = models.CharField(max_length=40, choices=CODE_CHOICES, unique=True)
    name = models.CharField(max_length=80)
    description = models.TextField(blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class CustomUserManager(UserManager):
    def staff_with_roles(self, *codes):
        return self.filter(is_active=True, user_type=CustomUser.UserType.STAFF, role__code__in=codes)


class CustomUser(AbstractUser):
    class UserType(models.TextChoices):
        STAFF = "staff", "Staff"
        CLIENT = "client", "Client"

    public_id = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    email = models.EmailField(unique=True)
    phone = models.CharField(max_length=30, blank=True)
    user_type = models.CharField(max_length=10, choices=UserType.choices, default=UserType.STAFF, db_index=True)
    role = models.ForeignKey(Role, on_delete=models.PROTECT, null=True, blank=True, related_name="users")
    country = models.ForeignKey(
        "core.CountryConfiguration", on_delete=models.SET_NULL, null=True, blank=True, related_name="users"
    )
    must_change_password = models.BooleanField(default=False)

    objects = CustomUserManager()

    class Meta:
        ordering = ["first_name", "last_name"]
        verbose_name = "user"

    def __str__(self):
        return self.get_full_name() or self.username

    @property
    def is_super_admin(self):
        return self.is_superuser or (self.role_id and self.role.code == Role.SUPER_ADMIN)

    def has_role(self, *codes):
        if self.is_superuser:
            return True
        return bool(self.role_id) and self.role.code in codes
