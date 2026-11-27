from django.contrib import admin

from .models import CoreValue, CountryConfiguration, CurrencyConfiguration, WebsiteSetting, Office


@admin.register(CurrencyConfiguration)
class CurrencyAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "symbol", "decimal_places", "is_active")


@admin.register(CountryConfiguration)
class CountryAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "currency", "tax_label", "default_tax_rate", "office_established", "is_active")
    list_editable = ("is_active",)
    fieldsets = (
        (None, {"fields": ("code", "name", "currency", "region_label", "display_order", "is_active")}),
        ("Tax (set by authorised administrators)", {"fields": ("tax_label", "default_tax_rate")}),
        ("Public contact details", {"fields": (
            "office_label", "office_established", "address", "phone", "phone_secondary", "email", "whatsapp",
            "operating_hours", "map_embed_url",
        )}),
    )


@admin.register(WebsiteSetting)
class WebsiteSettingAdmin(admin.ModelAdmin):
    fieldsets = (
        ("Identity & branding", {"fields": (
            "company_name", "short_name", "parent_company", "parent_company_url", "motto", "slogan",
            "logo", "logo_light", "favicon", "registration_number", "kra_pin",
        )}),
        ("Homepage", {"fields": (
            "hero_heading", "hero_subheading", "hero_image", "intro_heading", "intro_text", "intro_image",
            "cta_heading", "cta_text",
        )}),
        ("About Us", {"fields": (
            "about_overview", "about_background", "mission", "vision", "business_approach",
            "quality_assurance", "health_safety", "expansion_vision", "about_image",
        )}),
        ("Contact", {"fields": ("primary_email", "support_email", "primary_phone", "secondary_phone", "whatsapp_number")}),
        ("Social media", {"fields": (
            "linkedin_url", "facebook_url", "x_url", "instagram_url", "youtube_url", "tiktok_url",
        )}),
        ("Footer & notifications", {"fields": ("footer_text", "notification_emails", "receipt_copy_emails")}),
        ("Technician network", {"fields": ("availability_expiry_hours", "max_search_radius_km", "default_warranty_months")}),
        ("Call desk", {"fields": ("callback_open_time", "callback_close_time", "callback_days", "callback_target_minutes")}),
        ("Kiswahili text (shown on /sw/ pages; leave blank to show English)", {"classes": ("collapse",), "fields": (
            "slogan_sw", "motto_sw", "hero_heading_sw", "hero_subheading_sw", "intro_heading_sw", "intro_text_sw",
            "cta_heading_sw", "cta_text_sw", "about_overview_sw", "about_background_sw", "mission_sw", "vision_sw",
            "business_approach_sw", "quality_assurance_sw", "health_safety_sw", "expansion_vision_sw",
        )}),
    )

    def has_add_permission(self, request):
        return not WebsiteSetting.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(CoreValue)
class CoreValueAdmin(admin.ModelAdmin):
    list_display = ("title", "icon", "order", "is_active")
    list_editable = ("order", "is_active")


@admin.register(Office)
class OfficeAdmin(admin.ModelAdmin):
    list_display = ("name", "kind", "town", "country", "phone", "display_order", "is_published")
    list_editable = ("display_order", "is_published")
    list_filter = ("kind", "country", "is_published")
