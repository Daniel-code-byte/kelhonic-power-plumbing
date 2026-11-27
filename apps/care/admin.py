from django.contrib import admin

from .models import MaintenancePlan, PlanSubscription, WarrantyClaim


@admin.register(WarrantyClaim)
class WarrantyClaimAdmin(admin.ModelAdmin):
    list_display = ("reference", "customer_name", "job", "status", "within_warranty", "created_at")
    list_filter = ("status", "within_warranty")
    search_fields = ("reference", "customer_name", "phone", "job__reference")
    readonly_fields = ("reference", "public_id")


@admin.register(MaintenancePlan)
class MaintenancePlanAdmin(admin.ModelAdmin):
    list_display = ("name", "country", "trade", "visits_per_year", "price_per_year", "is_active")
    list_filter = ("country", "trade", "is_active")


@admin.register(PlanSubscription)
class PlanSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("reference", "customer_name", "plan", "status", "next_visit_on", "visits_done")
    list_filter = ("status", "plan")
    search_fields = ("reference", "customer_name", "phone")
    readonly_fields = ("reference", "public_id")
