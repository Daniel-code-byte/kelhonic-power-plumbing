"""
Business intelligence: revenue, collection, job funnel and turnaround.
Computed from live records each time. Money is grouped per currency and never
converted or added across currencies. Revenue = payments received less
completed refunds.
"""
from collections import defaultdict
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from statistics import median

from django.db.models import Sum
from django.utils import timezone

from apps.core.models import CurrencyConfiguration
from apps.core.money import ZERO

from .analytics import month_starts

PERIODS = [("3", "Last 3 months"), ("6", "Last 6 months"), ("12", "Last 12 months"), ("24", "Last 24 months")]


def _aware(d):
    return timezone.make_aware(datetime.combine(d, time.min))


def _key(d):
    return date(d.year, d.month, 1)


def invoice_line(inv, plan_invoices):
    """Which part of the business an invoice belongs to."""
    jobs = list(inv.field_jobs.all())
    if inv.pk in plan_invoices:
        return "Maintenance plans"
    if jobs:
        return "Technician jobs: " + ("plumbing" if jobs[0].service_type == "plumbing" else "electrical")
    if inv.project_id and inv.project.category_id:
        return inv.project.category.name
    if inv.quotation_id and inv.quotation.service_category_id:
        return inv.quotation.service_category.name
    return "Other"


def build(months=12, country=""):
    from apps.care.models import PlanSubscription
    from apps.finance.models import Payment, Refund
    from apps.invoices.models import Invoice
    from apps.network.models import FieldJob

    ms = month_starts(months)
    start = ms[0]
    since = _aware(start)
    labels = [m.strftime("%b %Y") for m in ms]
    currencies = list(CurrencyConfiguration.objects.filter(is_active=True).order_by("code"))

    pays = Payment.objects.filter(is_archived=False, payment_date__gte=start).select_related(
        "currency", "invoice", "invoice__project__category", "invoice__quotation__service_category", "invoice__country")
    refs = Refund.objects.filter(status=Refund.Status.COMPLETED, completed_at__gte=since).select_related("currency", "invoice__country")
    invs = Invoice.objects.exclude(status__in=[Invoice.Status.DRAFT, Invoice.Status.CANCELLED]).filter(issue_date__gte=start)
    jobs = FieldJob.objects.filter(created_at__gte=since)
    if country:
        pays = pays.filter(invoice__country__code=country)
        refs = refs.filter(invoice__country__code=country)
        invs = invs.filter(country__code=country)
        jobs = jobs.filter(town__region__country__code=country)
    pays = list(pays.prefetch_related("invoice__field_jobs"))
    plan_invoices = set(PlanSubscription.objects.exclude(invoice=None).values_list("invoice_id", flat=True))

    by_cur = {c.code: {"code": c.code, "symbol": c.symbol, "received": ZERO, "refunded": ZERO, "invoiced": ZERO,
                       "collected": ZERO, "outstanding": ZERO, "monthly": defaultdict(Decimal), "lines": defaultdict(Decimal),
                       "channels": defaultdict(Decimal), "countries": defaultdict(Decimal), "days_to_pay": []} for c in currencies}
    for p in pays:
        c = by_cur.get(p.currency.code)
        if not c:
            continue
        c["received"] += p.amount
        c["monthly"][_key(p.payment_date)] += p.amount
        c["lines"][invoice_line(p.invoice, plan_invoices)] += p.amount
        c["channels"]["Paystack (online)" if p.channel == "gateway" else p.get_method_display()] += p.amount
        c["countries"][p.invoice.country.name] += p.amount
    for r in refs:
        c = by_cur.get(r.currency.code)
        if c:
            c["refunded"] += r.amount
            c["monthly"][_key(timezone.localtime(r.completed_at).date())] -= r.amount
    for inv in invs.select_related("currency").prefetch_related("payments"):
        c = by_cur.get(inv.currency.code)
        if not c:
            continue
        c["invoiced"] += inv.total
        c["collected"] += min(inv.amount_paid, inv.total)
        c["outstanding"] += inv.outstanding
        if inv.status == Invoice.Status.PAID:
            last = max((p.payment_date for p in inv.payments.all() if not p.is_archived), default=None)
            if last:
                c["days_to_pay"].append(max(0, (last - inv.issue_date).days))

    money = []
    for c in by_cur.values():
        if not (c["received"] or c["invoiced"]):
            continue
        dtp = c.pop("days_to_pay")
        money.append({
            **{k: c[k] for k in ("code", "symbol", "received", "refunded", "invoiced", "outstanding")},
            "net": c["received"] - c["refunded"],
            "collection_rate": round(c["collected"] * 100 / c["invoiced"]) if c["invoiced"] else None,
            "days_to_pay": round(median(dtp)) if dtp else None,
            "monthly": [float(c["monthly"].get(m, 0)) for m in ms],
            "lines": sorted(((k, v) for k, v in c["lines"].items()), key=lambda x: -x[1]),
            "channels": sorted(((k, v) for k, v in c["channels"].items()), key=lambda x: -x[1]),
            "countries": sorted(((k, v) for k, v in c["countries"].items()), key=lambda x: -x[1]),
        })

    # Field job funnel and turnaround
    jl = list(jobs.only("status", "created_at", "approved_at", "paid_at", "started_at", "completed_at", "confirmed_at", "source"))
    reached = lambda *st: sum(1 for j in jl if j.status in st)  # noqa: E731
    later_than_approved = ("approved", "paid", "in_progress", "completed", "confirmed")
    funnel = [
        ("Logged or assigned", len(jl)),
        ("Approved and invoiced", reached(*later_than_approved)),
        ("Paid by the customer", reached("paid", "in_progress", "completed", "confirmed")),
        ("Work completed", reached("completed", "confirmed")),
        ("Confirmed by the office", reached("confirmed")),
    ]
    lost = reached("rejected", "cancelled")

    def gap(a, b):
        vals = [(getattr(j, b) - getattr(j, a)).total_seconds() / 3600 for j in jl if getattr(j, a) and getattr(j, b) and getattr(j, b) >= getattr(j, a)]
        return {"median_h": round(median(vals), 1) if vals else None, "n": len(vals)}

    turnaround = [
        ("Logged → approved by office", gap("created_at", "approved_at")),
        ("Approved → paid by customer", gap("approved_at", "paid_at")),
        ("Paid → work completed", gap("paid_at", "completed_at")),
        ("Completed → confirmed", gap("completed_at", "confirmed_at")),
        ("Whole job, logged → confirmed", gap("created_at", "confirmed_at")),
    ]
    monthly_jobs = defaultdict(lambda: [0, 0])
    for j in jl:
        monthly_jobs[_key(timezone.localtime(j.created_at).date())][0] += 1
        if j.completed_at:
            monthly_jobs[_key(timezone.localtime(j.completed_at).date())][1] += 1

    charts = {"labels": labels,
              "revenue": [{"label": f"{m['code']} net revenue", "data": m["monthly"]} for m in money],
              "jobs": {"logged": [monthly_jobs[m][0] for m in ms], "done": [monthly_jobs[m][1] for m in ms]} if jl else None}
    return {"money": money, "funnel": funnel, "funnel_top": max(1, len(jl)), "lost": lost, "turnaround": turnaround,
            "jobs_total": len(jl), "charts": charts if (money or jl) else None, "start": start}


def fmt_hours(h):
    if h is None:
        return "—"
    if h < 1:
        return "under 1 h"
    return f"{h:g} h" if h < 48 else f"{h / 24:.1f} days"
