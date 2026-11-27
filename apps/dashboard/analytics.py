"""
Overview analytics. Every figure is computed from database records at
request time; nothing is hardcoded. Money is always reported per currency —
KES and NGN are never added together or converted.
"""
from datetime import date, datetime, time

from django.conf import settings
from django.db.models import Count, Q, Sum
from django.db.models.functions import TruncMonth
from django.utils import timezone

from apps.accounts.permissions import Perm, get_permissions
from apps.audit.models import AuditLog
from apps.clients.models import Client
from apps.core.models import CountryConfiguration, CurrencyConfiguration
from apps.core.money import ZERO
from apps.enquiries.models import Enquiry
from apps.finance.models import Payment
from apps.invoices.models import Invoice
from apps.notifications.models import Notification
from apps.projects.models import Project
from apps.quotations.models import Quotation
from apps.services.models import ServiceCategory

ACTIVE_PROJECT_STATUSES = [
    Project.Status.PLANNING, Project.Status.AWAITING_APPROVAL, Project.Status.AWAITING_MATERIALS,
    Project.Status.IN_PROGRESS, Project.Status.ON_HOLD, Project.Status.UNDER_INSPECTION,
]


def month_starts(n=12, today=None):
    today = today or timezone.localdate()
    y, m = today.year, today.month
    out = []
    for _ in range(n):
        out.append(date(y, m, 1))
        m -= 1
        if m == 0:
            y, m = y - 1, 12
    return list(reversed(out))


def _as_date(value):
    return value.date() if hasattr(value, "date") and callable(value.date) else value


def monthly(qs, field, months, aggregate=None):
    """Return a list aligned with `months`: counts, or sums of `aggregate` field."""
    since = months[0]
    if qs.model._meta.get_field(field).get_internal_type() == "DateTimeField":
        since = timezone.make_aware(datetime.combine(since, time.min))
    rows = (
        qs.filter(**{f"{field}__gte": since})
        .annotate(m=TruncMonth(field))
        .values("m")
        .annotate(v=Sum(aggregate) if aggregate else Count("id"))
    )
    lookup = {_as_date(r["m"]): r["v"] for r in rows}
    return [float(lookup.get(m, 0) or 0) for m in months]


def _projects():
    qs = Project.objects.filter(is_archived=False)
    return qs if settings.DEBUG else qs.filter(is_sample=False)


def money_by_currency(qs, field):
    rows = qs.values("currency__code", "currency__symbol").annotate(total=Sum(field)).order_by("currency__code")
    found = {r["currency__code"]: r for r in rows}
    out = []
    for cur in CurrencyConfiguration.objects.filter(is_active=True):
        r = found.get(cur.code)
        out.append({"code": cur.code, "symbol": cur.symbol, "amount": (r["total"] if r else ZERO) or ZERO})
    return out


def build_overview(user):
    perms = get_permissions(user)
    months = month_starts(12)
    labels = [m.strftime("%b %Y") for m in months]
    ctx = {"kpis": [], "money": [], "charts": {}, "recent": [], "recent_kind": None, "month_labels": labels}

    enquiries = Enquiry.objects.filter(is_archived=False)
    quotations = Quotation.objects.filter(is_archived=False)
    projects = _projects()

    if Perm.VIEW_ENQUIRIES in perms:
        ctx["kpis"] += [
            {"label": "Total enquiries", "value": enquiries.count(), "icon": "inbox"},
            {"label": "New enquiries", "value": enquiries.filter(status=Enquiry.Status.NEW).count(), "icon": "envelope-exclamation", "accent": True},
        ]
        ctx["charts"]["enquiries"] = {"labels": labels, "data": monthly(enquiries, "created_at", months)}

    if Perm.VIEW_CLIENTS in perms:
        ctx["kpis"].append({"label": "Total clients", "value": Client.objects.filter(is_archived=False).count(), "icon": "people"})

    if Perm.VIEW_PROJECTS in perms:
        ctx["kpis"] += [
            {"label": "Active projects", "value": projects.filter(status__in=ACTIVE_PROJECT_STATUSES).count(), "icon": "kanban"},
            {"label": "Completed projects", "value": projects.filter(status=Project.Status.COMPLETED).count(), "icon": "check2-square"},
        ]
        status_counts = dict(projects.values_list("status").annotate(c=Count("id")))
        ctx["charts"]["project_status"] = {
            "labels": [label for value, label in Project.Status.choices],
            "data": [status_counts.get(value, 0) for value, _ in Project.Status.choices],
        }

    if Perm.VIEW_QUOTATIONS in perms:
        ctx["kpis"] += [
            {"label": "Pending quotations", "value": quotations.filter(status=Quotation.Status.PENDING_APPROVAL).count(), "icon": "hourglass-split", "accent": True},
            {"label": "Approved quotations", "value": quotations.filter(status=Quotation.Status.APPROVED).count(), "icon": "patch-check"},
        ]
        ctx["charts"]["quotations"] = {"labels": labels, "data": monthly(quotations, "issue_date", months)}

    if Perm.VIEW_NETWORK in perms or Perm.MANAGE_NETWORK in perms:
        from apps.network.models import FieldJob, PaymentReport, Payout, Professional
        live = [p for p in Professional.objects.listed() if p.live_status == "available"]
        ctx["kpis"] += [
            {"label": "Field jobs to approve", "value": FieldJob.objects.filter(status="logged").count(), "icon": "tools", "accent": True},
            {"label": "Technicians available now", "value": len(live), "icon": "person-check"},
            {"label": "Open payment reports", "value": PaymentReport.objects.exclude(status="resolved").count(), "icon": "shield-exclamation", "accent": True},
        ]
        if Perm.MANAGE_PAYOUTS in perms:
            ctx["kpis"].append({"label": "Technician payouts due", "value": Payout.objects.filter(status="pending").count(), "icon": "cash-stack", "accent": True})

    if Perm.CALL_CENTER in perms:
        from django.utils import timezone as _tz
        from apps.callcenter.models import CallbackRequest
        open_calls = CallbackRequest.objects.filter(status__in=CallbackRequest.OPEN)
        ctx["kpis"] += [
            {"label": "Call-backs waiting", "value": open_calls.count(), "icon": "telephone", "accent": True},
            {"label": "Overdue call-backs", "value": open_calls.filter(due_at__lt=_tz.now()).count(), "icon": "alarm", "accent": True},
        ]

    if Perm.VIEW_FINANCIALS in perms:
        countable = Invoice.objects.countable()
        outstanding = Invoice.objects.outstanding()
        payments = Payment.objects.filter(is_archived=False)
        ctx["kpis"].append({"label": "Outstanding invoices", "value": outstanding.count(), "icon": "receipt", "accent": True})
        invoiced = money_by_currency(countable, "total")
        paid = money_by_currency(payments, "amount")
        owed = []
        for cur in CurrencyConfiguration.objects.filter(is_active=True):
            rows = outstanding.filter(currency=cur).aggregate(t=Sum("total"), p=Sum("amount_paid"))
            owed.append({"code": cur.code, "symbol": cur.symbol, "amount": (rows["t"] or ZERO) - (rows["p"] or ZERO)})
        ctx["money"] = [
            {"label": "Total invoiced", "rows": invoiced},
            {"label": "Payments received", "rows": paid},
            {"label": "Outstanding balance", "rows": owed},
        ]
        ctx["charts"]["revenue"] = {
            "labels": labels,
            "datasets": [
                {"label": f"{cur.code} received", "data": monthly(payments.filter(currency=cur), "payment_date", months, "amount")}
                for cur in CurrencyConfiguration.objects.filter(is_active=True)
            ],
        }

    if Perm.VIEW_ENQUIRIES in perms or Perm.VIEW_PROJECTS in perms:
        cats = ServiceCategory.objects.order_by("order").annotate(
            enq=Count("enquiries", filter=Q(enquiries__is_archived=False), distinct=True),
            prj=Count("projects", filter=Q(projects__is_archived=False), distinct=True),
        )
        ctx["charts"]["services"] = {
            "labels": [c.short_title for c in cats],
            "datasets": (
                ([{"label": "Enquiries", "data": [c.enq for c in cats]}] if Perm.VIEW_ENQUIRIES in perms else [])
                + ([{"label": "Projects", "data": [c.prj for c in cats]}] if Perm.VIEW_PROJECTS in perms else [])
            ),
        }
        countries = list(CountryConfiguration.objects.active())
        datasets = []
        if Perm.VIEW_ENQUIRIES in perms:
            by = dict(enquiries.values_list("country").annotate(c=Count("id")))
            datasets.append({"label": "Enquiries", "data": [by.get(c.code, 0) for c in countries] + [by.get("OT", 0)]})
        if Perm.VIEW_QUOTATIONS in perms:
            by = dict(quotations.values_list("country__code").annotate(c=Count("id")))
            datasets.append({"label": "Quotations", "data": [by.get(c.code, 0) for c in countries] + [0]})
        if Perm.VIEW_PROJECTS in perms:
            by = dict(projects.values_list("country__code").annotate(c=Count("id")))
            datasets.append({"label": "Projects", "data": [by.get(c.code, 0) for c in countries] + [0]})
        ctx["charts"]["countries"] = {"labels": [c.name for c in countries] + ["Other"], "datasets": datasets}

    # Recent activity: the most informative feed this user may see.
    if Perm.VIEW_AUDIT_LOGS in perms:
        ctx["recent"] = list(AuditLog.objects.select_related("user")[:8])
        ctx["recent_kind"] = "audit"
    elif Perm.VIEW_ENQUIRIES in perms:
        ctx["recent"] = list(enquiries.select_related("service")[:8])
        ctx["recent_kind"] = "enquiries"
    else:
        ctx["recent"] = list(Notification.objects.filter(recipient=user)[:8])
        ctx["recent_kind"] = "notifications"

    ctx["has_data"] = any(k["value"] for k in ctx["kpis"])
    return ctx
