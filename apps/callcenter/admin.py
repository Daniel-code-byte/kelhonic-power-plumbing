from django.contrib import admin

from .models import CallAttempt, CallbackRequest


class AttemptInline(admin.TabularInline):
    model = CallAttempt
    extra = 0
    readonly_fields = ("created_at",)


@admin.register(CallbackRequest)
class CallbackRequestAdmin(admin.ModelAdmin):
    list_display = ("reference", "full_name", "phone", "topic", "priority", "status", "assigned_to", "due_at", "created_at")
    list_filter = ("status", "priority", "topic", "source", "country")
    search_fields = ("reference", "full_name", "phone", "email")
    readonly_fields = ("reference", "public_id", "created_at", "updated_at", "ip_address")
    inlines = [AttemptInline]
