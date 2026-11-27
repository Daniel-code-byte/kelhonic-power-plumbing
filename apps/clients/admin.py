from django.contrib import admin

from .models import Client


@admin.register(Client)
class ClientAdmin(admin.ModelAdmin):
    list_display = ("client_number", "name", "organisation", "email", "country", "category", "is_archived")
    list_filter = ("country", "category", "is_archived")
    search_fields = ("client_number", "name", "organisation", "email", "phone")
    readonly_fields = ("client_number", "public_id")

    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser
