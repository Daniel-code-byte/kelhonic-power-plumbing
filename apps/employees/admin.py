from django.contrib import admin

from .models import Department, Employee, EmployeeDocument


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("name", "code")


class EmployeeDocumentInline(admin.TabularInline):
    model = EmployeeDocument
    extra = 0
    fields = ("title", "original_name", "uploaded_by", "created_at")
    readonly_fields = ("original_name", "uploaded_by", "created_at")  # files are private: upload/download in the staff dashboard
    can_delete = True

    def has_add_permission(self, request, obj=None):
        return False


@admin.register(Employee)
class EmployeeAdmin(admin.ModelAdmin):
    list_display = ("employee_number", "full_name", "department", "position", "country", "employment_status")
    list_filter = ("department", "country", "employment_status")
    search_fields = ("employee_number", "full_name", "email", "phone")
    readonly_fields = ("employee_number", "public_id")
    inlines = [EmployeeDocumentInline]
