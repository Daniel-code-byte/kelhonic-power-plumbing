from django.contrib import admin

from .models import EtimsItem, EtimsSubmission


@admin.register(EtimsSubmission)
class EtimsSubmissionAdmin(admin.ModelAdmin):
    list_display = ("invoice", "kind", "invc_no", "status", "rcpt_no", "created_at")
    list_filter = ("status", "kind")
    readonly_fields = [f.name for f in EtimsSubmission._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EtimsItem)
class EtimsItemAdmin(admin.ModelAdmin):
    list_display = ("name", "item_code", "item_class", "registered_at")
