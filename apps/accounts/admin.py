from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import CustomUser, Role


@admin.register(Role)
class RoleAdmin(admin.ModelAdmin):
    list_display = ("name", "code")
    readonly_fields = ("code",)


@admin.register(CustomUser)
class CustomUserAdmin(UserAdmin):
    list_display = ("username", "email", "get_full_name", "user_type", "role", "country", "is_active")
    list_filter = ("user_type", "role", "country", "is_active", "is_staff")
    search_fields = ("username", "email", "first_name", "last_name", "phone")
    fieldsets = UserAdmin.fieldsets + (
        ("Kelhonic profile", {"fields": ("phone", "user_type", "role", "country", "must_change_password")}),
    )
    add_fieldsets = UserAdmin.add_fieldsets + (
        ("Kelhonic profile", {"fields": ("email", "first_name", "last_name", "user_type", "role", "country")}),
    )
