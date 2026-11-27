from django.contrib import admin

from .models import Expense, Payment, PaystackTransaction


@admin.register(Payment)
class PaymentAdmin(admin.ModelAdmin):
    list_display = ("reference", "invoice", "client", "amount", "currency", "method", "payment_date", "recorded_by")
    list_filter = ("method", "currency", "channel")
    search_fields = ("reference", "transaction_reference", "invoice__number")
    readonly_fields = ("reference", "public_id", "recorded_by")

    # Owner-only admin: add, edit and delete are allowed; the invoice balance is recalculated every time.
    def save_model(self, request, obj, form, change):
        if not change and not obj.recorded_by_id:
            obj.recorded_by = request.user
        if obj.invoice_id:
            obj.client_id = obj.invoice.client_id
            obj.currency_id = obj.invoice.currency_id
        super().save_model(request, obj, form, change)
        from apps.invoices.services import refresh_payment_status
        refresh_payment_status(obj.invoice)

    def delete_model(self, request, obj):
        invoice = obj.invoice
        super().delete_model(request, obj)
        from apps.invoices.services import refresh_payment_status
        refresh_payment_status(invoice)

    def delete_queryset(self, request, queryset):
        invoices = {p.invoice for p in queryset.select_related("invoice")}
        super().delete_queryset(request, queryset)
        from apps.invoices.services import refresh_payment_status
        for inv in invoices:
            refresh_payment_status(inv)


@admin.register(PaystackTransaction)
class PaystackTransactionAdmin(admin.ModelAdmin):
    list_display = ("reference", "invoice", "amount", "currency", "status", "email", "created_at")
    list_filter = ("status",)
    search_fields = ("reference", "email", "invoice__number")
    readonly_fields = [f.name for f in PaystackTransaction._meta.fields if f.name not in ("id",)]

    def has_add_permission(self, request):
        return False  # created only by the Paystack checkout


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ("reference", "category", "description", "amount", "currency", "expense_date", "approval_status")
    list_filter = ("category", "currency", "approval_status")
    search_fields = ("reference", "description", "supplier")
    readonly_fields = ("reference", "public_id")
    exclude = ("receipt",)
