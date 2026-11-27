from django.contrib import admin

from .models import SupportTicket, TicketMessage


class TicketMessageInline(admin.StackedInline):
    model = TicketMessage
    extra = 0
    readonly_fields = ("author", "created_at")


@admin.register(SupportTicket)
class SupportTicketAdmin(admin.ModelAdmin):
    list_display = ("reference", "subject", "client", "status", "created_at")
    list_filter = ("status",)
    search_fields = ("reference", "subject", "client__name")
    readonly_fields = ("reference", "public_id")
    inlines = [TicketMessageInline]
