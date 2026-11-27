from django.contrib import admin

from .models import Enquiry, EnquiryNote


class EnquiryNoteInline(admin.StackedInline):
    model = EnquiryNote
    extra = 0
    readonly_fields = ("author", "created_at")


@admin.register(Enquiry)
class EnquiryAdmin(admin.ModelAdmin):
    list_display = ("reference", "full_name", "service", "country", "project_type", "status", "assigned_to", "created_at")
    list_filter = ("status", "country", "service", "project_type", "source")
    search_fields = ("reference", "full_name", "email", "phone", "organisation", "city")
    readonly_fields = ("reference", "public_id", "ip_address", "user_agent", "consent_given", "consent_at", "attachment_original_name")
    exclude = ("attachment",)  # private file: downloaded via the permission-checked dashboard view
    date_hierarchy = "created_at"
    inlines = [EnquiryNoteInline]

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    def save_formset(self, request, form, formset, change):
        for obj in formset.save(commit=False):
            if isinstance(obj, EnquiryNote) and not obj.author_id:
                obj.author = request.user
            obj.save()
        formset.save_m2m()
