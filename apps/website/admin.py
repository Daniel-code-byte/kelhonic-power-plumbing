from django.contrib import admin
from django.utils.html import format_html

from .models import (FAQ, Accreditation, ClientLogo, CompanyStat, ContactMessage, Industry, LegalPage, PageHero, TeamMember,
                     Testimonial)


@admin.register(Industry)
class IndustryAdmin(admin.ModelAdmin):
    list_display = ("name", "order", "is_published")
    list_editable = ("order", "is_published")
    prepopulated_fields = {"slug": ("name",)}


@admin.register(FAQ)
class FAQAdmin(admin.ModelAdmin):
    list_display = ("question", "category", "order", "is_published")
    list_editable = ("order", "is_published")
    list_filter = ("category", "is_published")


@admin.register(Testimonial)
class TestimonialAdmin(admin.ModelAdmin):
    list_display = ("client_name", "organisation", "client_approved", "is_published")
    list_filter = ("client_approved", "is_published")


@admin.register(ContactMessage)
class ContactMessageAdmin(admin.ModelAdmin):
    list_display = ("subject", "full_name", "email", "country", "is_read", "created_at")
    list_filter = ("is_read", "country")
    search_fields = ("subject", "full_name", "email", "message")
    readonly_fields = ("ip_address", "consent_given", "created_at")


@admin.register(LegalPage)
class LegalPageAdmin(admin.ModelAdmin):
    list_display = ("title", "kind", "effective_date", "updated_at")


@admin.register(TeamMember)
class TeamMemberAdmin(admin.ModelAdmin):
    list_display = ("thumb", "full_name", "group", "role", "phone", "order", "is_published")
    list_display_links = ("thumb", "full_name")
    list_editable = ("order", "is_published")
    list_filter = ("group", "is_published")
    search_fields = ("full_name", "role", "bio", "phone", "email")
    readonly_fields = ("photo_preview", "created_at", "updated_at")
    fieldsets = (
        (None, {"fields": ("group", "full_name", "role", "order", "is_published"),
                "description": "Slots: 1 founder, 2 co-founders, 1 co-founding company and up to 15 team members."}),
        ("Photo / logo", {"fields": ("photo", "photo_preview")}),
        ("Bio / profile", {"fields": ("bio",)}),
        ("Contact", {"fields": (("phone", "show_phone"), ("email", "show_email"), "website_url", "linkedin_url")}),
        ("Record", {"fields": ("created_at", "updated_at"), "classes": ("collapse",)}),
    )

    def get_ordering(self, request):
        from django.db.models import Case, IntegerField, Value, When
        return [Case(*[When(group=g, then=Value(i)) for i, g in enumerate(TeamMember.SLOTS)], output_field=IntegerField()),
                "order", "full_name"]

    def changelist_view(self, request, extra_context=None):
        extra_context = {**(extra_context or {}), "slot_usage": TeamMember.slot_usage()}
        return super().changelist_view(request, extra_context=extra_context)

    @admin.display(description="")
    def thumb(self, obj):
        if obj.photo:
            return format_html('<img src="{}" alt="" style="width:40px;height:50px;object-fit:cover;border-radius:4px">', obj.photo.url)
        return format_html('<span style="display:inline-grid;place-items:center;width:40px;height:50px;background:#102B50;color:#E7A94B;border-radius:4px;font-weight:700">{}</span>', obj.initials)

    @admin.display(description="Current photo")
    def photo_preview(self, obj):
        if obj and obj.photo:
            return format_html('<img src="{}" alt="" style="max-width:220px;border-radius:6px">', obj.photo.url)
        return "No photo uploaded yet."


@admin.register(PageHero)
class PageHeroAdmin(admin.ModelAdmin):
    list_display = ("preview", "page", "updated_at")
    list_display_links = ("preview", "page")
    readonly_fields = ("current",)
    fields = ("page", "image", "current")

    @admin.display(description="")
    def preview(self, obj):
        return format_html('<img src="{}" alt="" style="width:120px;height:50px;object-fit:cover;border-radius:4px">', obj.image.url) if obj.image else ""

    @admin.display(description="Current picture")
    def current(self, obj):
        return format_html('<img src="{}" alt="" style="max-width:420px;border-radius:6px">', obj.image.url) if obj and obj.image else "None yet: the page uses its built-in default picture."


@admin.register(ClientLogo)
class ClientLogoAdmin(admin.ModelAdmin):
    list_display = ("name", "permission_given", "order", "is_published")
    list_editable = ("order", "is_published")


@admin.register(CompanyStat)
class CompanyStatAdmin(admin.ModelAdmin):
    list_display = ("__str__", "order", "is_published")
    list_editable = ("order", "is_published")


@admin.register(Accreditation)
class AccreditationAdmin(admin.ModelAdmin):
    list_display = ("name", "issuer", "reference", "valid_until", "order", "is_published")
    list_editable = ("order", "is_published")
