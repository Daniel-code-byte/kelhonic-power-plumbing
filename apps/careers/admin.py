from django.contrib import admin

from .models import JobApplication, JobVacancy


@admin.register(JobVacancy)
class JobVacancyAdmin(admin.ModelAdmin):
    list_display = ("title", "employment_type", "country", "work_location", "deadline", "is_published")
    list_filter = ("employment_type", "country", "is_published", "is_archived")
    prepopulated_fields = {"slug": ("title",)}
    search_fields = ("title", "department")


@admin.register(JobApplication)
class JobApplicationAdmin(admin.ModelAdmin):
    list_display = ("reference", "full_name", "vacancy", "country", "status", "created_at")
    list_filter = ("status", "vacancy", "country")
    search_fields = ("reference", "full_name", "email")
    readonly_fields = ("reference", "public_id", "cv_original_name", "consent_given", "consent_at", "ip_address")
    exclude = ("cv",)  # private file: downloaded via the permission-checked dashboard view

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
