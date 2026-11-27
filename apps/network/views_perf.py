"""Workforce: technician performance, commission statements."""
from datetime import date

from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.accounts.permissions import Perm, dashboard_required
from apps.dashboard.listing import csv_response

from . import performance as perf
from .models import FieldJob, Payout, Professional


def _period(request):
    p = request.GET.get("period", "90")
    return p if p in dict(perf.PERIODS) else "90"


@dashboard_required(Perm.VIEW_ANALYTICS, Perm.MANAGE_NETWORK)
def performance(request):
    period = _period(request)
    profession = request.GET.get("trade") if request.GET.get("trade") in ("electrician", "plumber") else None
    rows = perf.ranked(period, profession)
    active = [r for r in rows if r["jobs"]]
    totals = {
        "jobs": sum(r["jobs"] for r in rows), "done": sum(r["done"] for r in rows),
        "disputes": sum(r["disputes"] + r["claims"] for r in rows), "owed": sum(r["owed"] for r in rows),
        "rating": round(sum(r["rating"] * r["reviews"] for r in rows if r["rating"]) /
                        max(1, sum(r["reviews"] for r in rows if r["rating"])), 1) if any(r["rating"] for r in rows) else None,
    }
    from django.db.models import Count
    from .models import GoogleReviewClick
    start = perf.period_start(period)
    clicks = GoogleReviewClick.objects.all()
    if start:
        clicks = clicks.filter(created_at__date__gte=start)
    google = list(clicks.values("office__town").annotate(n=Count("id")).order_by("-n"))
    from apps.core.models import Office
    google_setup = Office.objects.filter(is_published=True).exclude(google_review_url="").exists()
    return render(request, "network/dash/performance.html", {
        "google": google, "google_total": sum(g["n"] for g in google), "google_setup": google_setup,
        "rows": rows, "active_count": len(active), "totals": totals, "period": period, "periods": perf.PERIODS,
        "trade": profession or "", "crumbs": [("Technician performance", None)],
    })


@dashboard_required(Perm.VIEW_ANALYTICS, Perm.MANAGE_NETWORK, Perm.MANAGE_PAYOUTS)
def performance_pro(request, public_id):
    pro = get_object_or_404(Professional.objects.select_related("employee"), public_id=public_id)
    period = _period(request)
    s = perf.stats_for([pro], perf.period_start(period))[pro.pk]
    jobs = FieldJob.objects.filter(professional=pro).select_related("town").order_by("-created_at")[:15]
    payouts = Payout.objects.filter(professional=pro).select_related("job", "currency").order_by("-created_at")[:15]
    from apps.care.models import WarrantyClaim
    claims = WarrantyClaim.objects.filter(job__professional=pro).select_related("job").order_by("-created_at")[:10]
    today = timezone.localdate()
    return render(request, "network/dash/performance_pro.html", {
        "pro": pro, "s": s, "period": period, "periods": perf.PERIODS, "months": perf.monthly(pro),
        "jobs": jobs, "payouts": payouts, "claims": claims, "reviews": pro.reviews.filter(is_published=True)[:5],
        "statement_from": today.replace(day=1), "statement_to": today,
        "crumbs": [("Technician performance", reverse("netdash:performance")), (pro.display_name, None)],
    })


@dashboard_required(Perm.MANAGE_PAYOUTS, Perm.VIEW_ANALYTICS)
def commission_statement(request, public_id):
    """CSV of every payout for one technician between two dates, with the job it was earned on."""
    pro = get_object_or_404(Professional, public_id=public_id)
    today = timezone.localdate()
    start = parse_date(request.GET.get("from", "") or "") or today.replace(day=1)
    end = parse_date(request.GET.get("to", "") or "") or today
    if start > end:
        start, end = end, start
    qs = (Payout.objects.filter(professional=pro, created_at__date__gte=start, created_at__date__lte=end)
          .select_related("job", "currency").order_by("created_at"))
    rows = [[p.created_at.date().isoformat(), p.reference, p.job.reference if p.job_id else "", p.job.customer_name if p.job_id else "",
             p.currency.code, f"{p.job_amount:.2f}", p.basis, f"{p.amount:.2f}", p.get_status_display(),
             p.paid_at.date().isoformat() if p.paid_at else "", p.method, p.transaction_reference] for p in qs]
    earned = sum((p.amount for p in qs if p.status != Payout.Status.CANCELLED), 0)
    paid = sum((p.amount for p in qs if p.status == Payout.Status.PAID), 0)
    rows += [[], ["", "", "", "Total earned", "", "", "", f"{earned:.2f}"], ["", "", "", "Paid", "", "", "", f"{paid:.2f}"],
             ["", "", "", "Still owed", "", "", "", f"{earned - paid:.2f}"]]
    name = f"commission-{pro.display_name.lower().replace(' ', '-')[:30]}-{start:%Y%m%d}-{end:%Y%m%d}"
    return csv_response(name, ["Date", "Payout", "Job", "Customer", "Currency", "Job amount", "Basis", "Commission", "Status",
                               "Paid on", "Method", "Transaction"], rows)
