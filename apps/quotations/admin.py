from django.contrib import admin

from .models import Quotation, QuotationItem, QuotationRevision
from .services import recalculate


class QuotationItemInline(admin.TabularInline):
    model = QuotationItem
    extra = 1


@admin.register(Quotation)
class QuotationAdmin(admin.ModelAdmin):
    list_display = ("number", "client", "project_title", "currency", "grand_total", "status", "issue_date")
    list_filter = ("status", "country", "currency")
    search_fields = ("number", "project_title", "client__name", "client__organisation")
    readonly_fields = ("number", "public_id", "subtotal", "tax_amount", "grand_total", "revision", "approved_by", "approved_at")
    inlines = [QuotationItemInline]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        recalculate(form.instance)


@admin.register(QuotationRevision)
class QuotationRevisionAdmin(admin.ModelAdmin):
    list_display = ("quotation", "revision_number", "changed_by", "created_at")

    def has_change_permission(self, request, obj=None):  # revision snapshots are history; view or delete only
        return False
