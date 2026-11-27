from django.contrib import admin

from .models import Material, PurchaseOrder, StockMovement, Store, Supplier


@admin.register(Material)
class MaterialAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "category", "unit", "cost_price", "sell_price", "reorder_level")
    search_fields = ("code", "name")


@admin.register(Store)
class StoreAdmin(admin.ModelAdmin):
    list_display = ("name", "office", "country", "is_active")


admin.site.register(Supplier)
admin.site.register(PurchaseOrder)


@admin.register(StockMovement)
class StockMovementAdmin(admin.ModelAdmin):
    list_display = ("created_at", "material", "store", "kind", "quantity", "balance_after")
    readonly_fields = [f.name for f in StockMovement._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
