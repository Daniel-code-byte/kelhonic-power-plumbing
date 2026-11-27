"""Dashboard pages: overview, notifications, roles matrix, audit logs."""
import json

from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import Resolver404, resolve
from django.utils import timezone
from django.utils.dateparse import parse_date
from django.views.decorators.http import require_POST

from apps.accounts.models import Role
from apps.accounts.permissions import ROLE_PERMISSIONS, Perm, dashboard_required
from apps.audit.models import AuditLog
from apps.notifications.models import Notification

from .analytics import build_overview


@dashboard_required()
def overview(request):
    data = build_overview(request.user)
    data["charts_json"] = data.pop("charts")
    hour = timezone.localtime().hour
    data["greeting"] = "morning" if hour < 12 else "afternoon" if hour < 17 else "evening"
    return render(request, "dashboard/overview.html", data)


# ---------------------------------------------------------------- notifications
@dashboard_required()
def notifications(request):
    qs = Notification.objects.filter(recipient=request.user)
    show = request.GET.get("show", "all")
    if show == "unread":
        qs = qs.filter(is_read=False)
    page = Paginator(qs, 20).get_page(request.GET.get("page"))
    return render(request, "dashboard/notifications.html", {"page_obj": page, "show": show,
                                                            "crumbs": [("Notifications", None)]})


def _internal_link(link):
    """Follow a notification link only if it resolves to a real dashboard page."""
    if not link or not link.startswith("/dashboard/"):
        return None
    try:
        resolve(link.split("?")[0])
        return link
    except Resolver404:
        return None


@require_POST
@dashboard_required()
def notification_open(request, pk):
    n = get_object_or_404(Notification, pk=pk, recipient=request.user)  # scoped: no access to others'
    if not n.is_read:
        n.is_read, n.read_at = True, timezone.now()
        n.save(update_fields=["is_read", "read_at", "updated_at"])
    return redirect(_internal_link(n.link) or "dashboard:notifications")


@require_POST
@dashboard_required()
def notifications_mark_all(request):
    n = Notification.objects.filter(recipient=request.user, is_read=False).update(is_read=True, read_at=timezone.now())
    messages.success(request, f"{n} notification{'s' if n != 1 else ''} marked as read.")
    return redirect("dashboard:notifications")


# ---------------------------------------------------------------- roles
@dashboard_required(Perm.VIEW_ROLES)
def roles(request):
    role_list = list(Role.objects.order_by("id"))
    perm_rows = [
        {"code": code, "label": label, "cells": [code in ROLE_PERMISSIONS.get(r.code, set()) for r in role_list]}
        for code, label in Perm.LABELS.items()
    ]
    for r in role_list:
        r.active_users = r.users.filter(is_active=True).count()
    return render(request, "dashboard/roles.html", {"role_list": role_list, "perm_rows": perm_rows,
                                                    "crumbs": [("Roles & permissions", None)]})


# ---------------------------------------------------------------- audit logs
@dashboard_required(Perm.VIEW_AUDIT_LOGS)
def audit_logs(request):
    qs = AuditLog.objects.select_related("user")
    action = request.GET.get("action", "")
    q = request.GET.get("q", "").strip()
    date_from = parse_date(request.GET.get("from", "") or "")
    date_to = parse_date(request.GET.get("to", "") or "")
    if action in AuditLog.Action.values:
        qs = qs.filter(action=action)
    if q:
        qs = qs.filter(username__icontains=q) | qs.filter(object_repr__icontains=q)
    if date_from:
        qs = qs.filter(timestamp__date__gte=date_from)
    if date_to:
        qs = qs.filter(timestamp__date__lte=date_to)
    page = Paginator(qs.order_by("-timestamp"), 30).get_page(request.GET.get("page"))
    for entry in page:
        entry.details_pretty = json.dumps(entry.details, indent=2) if entry.details else ""
    return render(request, "dashboard/audit_logs.html", {
        "page_obj": page, "actions": AuditLog.Action.choices, "f_action": action, "q": q,
        "f_from": request.GET.get("from", ""), "f_to": request.GET.get("to", ""),
        "crumbs": [("Audit logs", None)],
    })
