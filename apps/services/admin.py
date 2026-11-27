from django.contrib import admin

from .models import Service, ServiceCategory


class ServiceInline(admin.TabularInline):
    model = Service
    extra = 1
    fields = ("name", "description", "order", "is_active")


@admin.register(ServiceCategory)
class ServiceCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "line", "order", "is_active")
    list_editable = ("order", "is_active")
    prepopulated_fields = {"slug": ("name",)}
    inlines = [ServiceInline]

    def has_add_permission(self, request):
        # Only four service lines are permitted by the business scope.
        return ServiceCategory.objects.count() < len(ServiceCategory.Line.choices)
