from django.contrib import admin

from .models import DataRequest, EmailOptOut


@admin.register(DataRequest)
class DataRequestAdmin(admin.ModelAdmin):
    list_display = ("reference", "kind", "full_name", "email", "status", "due_on")
    list_filter = ("kind", "status")
    search_fields = ("reference", "full_name", "email")


@admin.register(EmailOptOut)
class EmailOptOutAdmin(admin.ModelAdmin):
    list_display = ("email", "source", "created_at")
    search_fields = ("email",)
