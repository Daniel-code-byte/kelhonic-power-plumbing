from django.contrib import admin

from .models import Project, ProjectAssignment, ProjectImage, ProjectMilestone, ProjectDocument, ProjectUpdate


class ProjectImageInline(admin.TabularInline):
    model = ProjectImage
    extra = 0


class MilestoneInline(admin.TabularInline):
    model = ProjectMilestone
    extra = 0


class AssignmentInline(admin.TabularInline):
    model = ProjectAssignment
    extra = 0


class UpdateInline(admin.StackedInline):
    model = ProjectUpdate
    extra = 0
    fields = ("kind", "body", "progress", "client_visible", "author")
    readonly_fields = ("author",)


class DocumentInline(admin.TabularInline):
    model = ProjectDocument
    extra = 0
    fields = ("title", "kind", "client_visible", "original_name", "uploaded_by", "created_at")
    readonly_fields = ("original_name", "uploaded_by", "created_at")  # files are private: upload/download in the staff dashboard

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    list_display = ("reference", "title", "client", "category", "country", "status", "progress", "is_public", "is_featured")
    list_filter = ("category", "country", "status", "is_public", "is_featured", "is_archived")
    search_fields = ("reference", "title", "location", "client_name", "client__name")
    readonly_fields = ("reference", "public_id")
    prepopulated_fields = {"slug": ("title",)}
    inlines = [AssignmentInline, MilestoneInline, UpdateInline, DocumentInline, ProjectImageInline]

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
