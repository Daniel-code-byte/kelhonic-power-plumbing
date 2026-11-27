from django.contrib import admin

from .models import Invoice, InvoiceItem
from .services import recalculate


class InvoiceItemInline(admin.TabularInline):
    model = InvoiceItem
    extra = 1


@admin.register(Invoice)
class InvoiceAdmin(admin.ModelAdmin):
    list_display = ("number", "client", "currency", "total", "amount_paid", "status", "due_date")
    list_filter = ("status", "country", "currency")
    search_fields = ("number", "client__name", "client__organisation")
    readonly_fields = ("number", "public_id", "subtotal", "tax_amount", "total", "amount_paid")
    inlines = [InvoiceItemInline]

    def save_related(self, request, form, formsets, change):
        super().save_related(request, form, formsets, change)
        recalculate(form.instance)
