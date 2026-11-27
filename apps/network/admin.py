from django.contrib import admin

from .models import ContactEvent, FieldJob, FieldJobItem, PaymentReport, Payout, Professional, ReceiptCheck, Region, Review, ServiceArea, Town


@admin.register(Region)
class RegionAdmin(admin.ModelAdmin):
    list_display = ("name", "country", "code", "kind")
    list_filter = ("country", "kind")
    search_fields = ("name", "code")


@admin.register(Town)
class TownAdmin(admin.ModelAdmin):
    list_display = ("name", "region", "is_neighbourhood", "latitude", "longitude")
    list_filter = ("region__country", "is_neighbourhood")
    search_fields = ("name", "region__name")
    autocomplete_fields = ("region",)


class ServiceAreaInline(admin.TabularInline):
    model = ServiceArea
    extra = 1
    autocomplete_fields = ("town",)


@admin.register(Professional)
class ProfessionalAdmin(admin.ModelAdmin):
    list_display = ("display_name", "profession", "is_approved", "is_listed", "consent_given", "status", "status_set_at")
    list_filter = ("profession", "is_approved", "is_listed", "employee__country")
    search_fields = ("display_name", "call_phone", "employee__full_name")
    readonly_fields = ("slug", "approved_by", "approved_at", "consent_at", "status_set_at")
    inlines = [ServiceAreaInline]


class FieldJobItemInline(admin.TabularInline):
    model = FieldJobItem
    extra = 0


@admin.register(FieldJob)
class FieldJobAdmin(admin.ModelAdmin):
    list_display = ("reference", "customer_name", "professional", "town", "status", "created_at")
    list_filter = ("status", "service_type", "town__region__country")
    search_fields = ("reference", "customer_name", "customer_phone", "professional__display_name")
    readonly_fields = ("reference", "client", "quotation", "invoice", "approved_by", "approved_at", "paid_at", "completed_at",
                       "confirmed_by", "confirmed_at")
    inlines = [FieldJobItemInline]


@admin.register(Payout)
class PayoutAdmin(admin.ModelAdmin):
    list_display = ("reference", "professional", "job", "amount", "currency", "status", "paid_at")
    list_filter = ("status",)
    search_fields = ("reference", "professional__display_name", "job__reference")
    readonly_fields = ("reference", "job", "professional", "currency", "job_amount", "amount", "basis", "paid_by", "paid_at")

    def has_add_permission(self, request):
        return False  # created only when the office confirms a paid job


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ("professional", "rating", "reviewer_name", "is_published", "created_at")
    list_filter = ("is_published", "rating")
    readonly_fields = ("job", "professional", "rating", "reviewer_name", "comment")

    def has_add_permission(self, request):
        return False  # only customers with a paid job can review


@admin.register(PaymentReport)
class PaymentReportAdmin(admin.ModelAdmin):
    list_display = ("reference", "reporter_name", "technician_name", "status", "created_at")
    list_filter = ("status",)
    readonly_fields = ("reference", "ip_address")


@admin.register(ReceiptCheck)
class ReceiptCheckAdmin(admin.ModelAdmin):
    list_display = ("reference", "amount", "genuine", "created_at")
    list_filter = ("genuine",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(ContactEvent)
class ContactEventAdmin(admin.ModelAdmin):
    list_display = ("professional", "kind", "created_at")
    list_filter = ("kind",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False
