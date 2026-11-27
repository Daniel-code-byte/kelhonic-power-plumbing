"""Permanent deletion of dashboard records, with confirmation, permission checks and audit logging.

Only the owner (superuser) and the Super Admin role hold Perm.DELETE_RECORDS. Records still referenced by
other records (e.g. a client with invoices) are protected: the user is told exactly what blocks the delete.
"""
from apps.core.utils import safe_next
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.db.models import ProtectedError, RestrictedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse

from apps.accounts.models import CustomUser, Role
from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action


def _registry():
    from apps.careers.models import JobApplication, JobVacancy
    from apps.clients.models import Client
    from apps.employees.models import Employee
    from apps.enquiries.models import Enquiry
    from apps.finance.models import Expense, Payment
    from apps.invoices.models import Invoice
    from apps.notifications.models import Notification
    from apps.portal.models import SupportTicket
    from apps.projects.models import Project
    from apps.quotations.models import Quotation
    from apps.network.models import FieldJob, PaymentReport, Professional, Town
    from apps.website.models import ContactMessage
    from apps.callcenter.models import CallbackRequest
    # kind: (model, lookup field, module permission, list url name, singular label)
    return {
        "enquiry": (Enquiry, "public_id", Perm.MANAGE_ENQUIRIES, "dashboard:enquiries", "enquiry"),
        "client": (Client, "public_id", Perm.MANAGE_CLIENTS, "dashboard:clients", "client"),
        "quotation": (Quotation, "public_id", Perm.MANAGE_QUOTATIONS, "dashboard:quotations", "quotation"),
        "project": (Project, "public_id", Perm.MANAGE_PROJECTS, "dashboard:projects", "project"),
        "employee": (Employee, "public_id", Perm.MANAGE_EMPLOYEES, "dashboard:employees", "employee"),
        "invoice": (Invoice, "public_id", Perm.MANAGE_INVOICES, "dashboard:invoices", "invoice"),
        "payment": (Payment, "public_id", Perm.MANAGE_PAYMENTS, "dashboard:payments", "payment"),
        "expense": (Expense, "public_id", Perm.MANAGE_EXPENSES, "dashboard:expenses", "expense"),
        "ticket": (SupportTicket, "public_id", Perm.MANAGE_SUPPORT, "dashboard:support", "support request"),
        "vacancy": (JobVacancy, "pk", Perm.MANAGE_CAREERS, "dashboard:careers", "vacancy"),
        "application": (JobApplication, "public_id", Perm.MANAGE_CAREERS, "dashboard:careers", "job application"),
        "user": (CustomUser, "public_id", Perm.MANAGE_USERS, "dashboard:users", "user"),
        "message": (ContactMessage, "pk", Perm.MANAGE_CONTENT, "dashboard:content_messages", "contact message"),
        "notification": (Notification, "pk", Perm.VIEW_OVERVIEW, "dashboard:notifications", "notification"),
        "technician": (Professional, "public_id", Perm.MANAGE_NETWORK, "netdash:pros", "technician profile"),
        "fieldjob": (FieldJob, "public_id", Perm.MANAGE_NETWORK, "netdash:jobs", "field job"),
        "town": (Town, "pk", Perm.MANAGE_NETWORK, "netdash:coverage", "town"),
        "paymentreport": (PaymentReport, "pk", Perm.MANAGE_NETWORK, "netdash:integrity", "payment report"),
        "callback": (CallbackRequest, "public_id", Perm.MANAGE_CALL_CENTER, "calls:queue", "call-back request"),
    }


def kind_for(obj):
    for kind, (model, *_rest) in _registry().items():
        if isinstance(obj, model):
            return kind
    return None


def can_delete(user, obj):
    kind = kind_for(obj)
    if not kind or not has_perm(user, Perm.DELETE_RECORDS):
        return False
    _, _, perm, _, _ = _registry()[kind]
    if not has_perm(user, perm):
        return False
    if kind == "notification":
        return obj.recipient_id == user.pk
    if kind == "user":
        return obj.pk != user.pk and (user.is_superuser or not obj.is_superuser)
    return True


def delete_url(user, obj):
    if not can_delete(user, obj):
        return ""
    kind = kind_for(obj)
    _, field, *_ = _registry()[kind]
    return reverse("dashboard:delete", args=[kind, str(getattr(obj, field))])


def _blockers(exc):
    names = {}
    for o in list(getattr(exc, "protected_objects", None) or getattr(exc, "restricted_objects", None) or []):
        label = str(o._meta.verbose_name_plural)
        names[label] = names.get(label, 0) + 1
    return ", ".join(f"{n} {label}" for label, n in names.items())


@dashboard_required(Perm.DELETE_RECORDS)
def delete_record(request, kind, key):
    reg = _registry()
    if kind not in reg:
        raise Http404
    model, field, _, list_url, label = reg[kind]
    try:
        obj = get_object_or_404(model, **{field: key})
    except (ValueError, TypeError):
        raise Http404
    if not can_delete(request.user, obj):
        raise PermissionDenied("You can't delete this record.")
    if kind == "user" and obj.role_id and obj.role.code == Role.SUPER_ADMIN and obj.is_active:
        others = CustomUser.objects.filter(is_active=True, role__code=Role.SUPER_ADMIN).exclude(pk=obj.pk)
        if not others.exists() and not CustomUser.objects.filter(is_active=True, is_superuser=True).exclude(pk=obj.pk).exists():
            messages.error(request, "You can't delete the last active Super Admin.")
            return redirect(list_url)
    name = str(obj)
    if request.method == "POST":
        invoice = getattr(obj, "invoice", None) if kind == "payment" else None
        try:
            with transaction.atomic():
                log_action(AuditLog.Action.DELETED, request=request, obj=obj, details={"kind": kind, "name": name[:200]})
                obj.delete()
                if invoice is not None:
                    from apps.invoices.services import refresh_payment_status
                    refresh_payment_status(invoice)
        except (ProtectedError, RestrictedError) as exc:
            messages.error(request, f"“{name}” can't be deleted because it is still linked to {_blockers(exc)}. "
                                    f"Delete those first, or archive this {label} instead.")
            back = safe_next(request, request.POST.get("back"), list_url)
            try:
                return redirect(back)
            except NoReverseMatch:
                return redirect(list_url)
        messages.success(request, f"Deleted {label} “{name}”.")
        return redirect(list_url)
    return render(request, "dashboard/generic/confirm_delete.html", {
        "obj": obj, "label": label, "name": name, "cancel_url": request.META.get("HTTP_REFERER") or reverse(list_url),
        "page_title": f"Delete {label}",
        "warning": "The linked invoice's balance and status will be recalculated." if kind == "payment" else "",
    })
