from django import template
from django.utils.html import format_html

from apps.accounts.permissions import has_perm
from apps.core.money import format_money

register = template.Library()

TONES = {
    "running": "info", "ok": "ok",
    # enquiries
    "new": "warn", "contacted": "info", "assessment_required": "info", "quotation_in_progress": "info",
    "quotation_sent": "info", "negotiation": "info", "won": "ok", "lost": "bad", "archived": "neutral",
    # quotations
    "draft": "neutral", "pending_approval": "warn", "approved": "ok", "sent": "info", "accepted": "ok",
    "rejected": "bad", "expired": "neutral",
    # projects
    "planning": "neutral", "awaiting_approval": "warn", "awaiting_materials": "warn", "in_progress": "info",
    "on_hold": "warn", "under_inspection": "info", "completed": "ok", "cancelled": "bad",
    # invoices
    "issued": "info", "partially_paid": "warn", "paid": "ok", "overdue": "bad",
    # expenses / applications / tickets / employees
    "pending": "warn", "received": "warn", "under_review": "info", "shortlisted": "info", "interview": "info",
    "open": "warn", "awaiting_client": "info", "resolved": "ok", "closed": "neutral",
    "active": "ok", "probation": "info", "on_leave": "warn", "suspended": "bad", "exited": "neutral",
    "success": "ok", "failed": "bad", "abandoned": "neutral", "mismatch": "bad", "initialized": "neutral",
    # field jobs / technician status
    "verified": "ok", "requested": "warn", "processing": "info", "reviewing": "info", "paused": "warn",
    "dismissed": "neutral", "open_flag": "bad",
    # call desk
    "assigned": "info", "scheduled": "info", "unreachable": "bad", "urgent": "bad", "high": "warn", "normal": "neutral",
    "logged": "warn", "confirmed": "ok", "available": "ok", "busy": "warn", "offline": "neutral", "investigating": "info",
}


@register.simple_tag
def badge(value, label=None):
    return format_html('<span class="d-badge d-badge--{}">{}</span>', TONES.get(str(value), "neutral"), label or value)


@register.filter
def money(amount, currency):
    if amount is None or currency is None:
        return "—"
    return format_money(amount, currency)


@register.simple_tag(takes_context=True)
def can(context, *perms):
    return has_perm(context["request"].user, *perms)


@register.filter
def get_item(d, key):
    return d.get(key) if hasattr(d, "get") else None


@register.simple_tag(takes_context=True)
def delete_link(context, obj):
    """URL of the delete-confirmation page for obj, or "" if the current user may not delete it."""
    from apps.dashboard.views_delete import delete_url
    request = context.get("request")
    if not request or obj is None or not getattr(obj, "pk", None):
        return ""
    return delete_url(request.user, obj)
