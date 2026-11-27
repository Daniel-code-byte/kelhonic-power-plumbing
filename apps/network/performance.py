"""Technician performance figures, computed from jobs, reviews, claims and payouts."""
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal

from django.db.models import Avg, Count, Q, Sum
from django.utils import timezone

from .models import FieldJob, Payout, Professional, Review

PERIODS = [("30", "Last 30 days"), ("90", "Last 90 days"), ("365", "Last 12 months"), ("all", "All time")]
ON_TIME_GRACE = timedelta(minutes=60)
DONE = (FieldJob.Status.COMPLETED, FieldJob.Status.CONFIRMED)
LOST = (FieldJob.Status.REJECTED, FieldJob.Status.CANCELLED)


def period_start(code):
    if code == "all":
        return None
    try:
        days = int(code)
    except (TypeError, ValueError):
        days = 90
    return timezone.now() - timedelta(days=days)


def _pct(n, d):
    return round(n * 100 / d) if d else None


def stats_for(pros, since=None):
    """Return {pro_id: stats dict}. One pass over each related table, so it stays cheap for a few hundred technicians."""
    ids = [p.pk for p in pros]
    out = {pk: {"jobs": 0, "done": 0, "lost": 0, "open": 0, "scheduled": 0, "on_time": 0, "turnaround_h": [],
                "disputes": 0, "claims": 0, "rating": None, "reviews": 0, "billed": Decimal("0"),
                "earned": Decimal("0"), "paid_out": Decimal("0"), "owed": Decimal("0"), "currency": None} for pk in ids}
    jobs = FieldJob.objects.filter(professional_id__in=ids).select_related("invoice", "invoice__currency")
    if since:
        jobs = jobs.filter(created_at__gte=since)
    for j in jobs.only("professional_id", "status", "scheduled_for", "started_at", "arrived_at", "created_at", "completed_at",
                       "disputed_at", "invoice__total", "invoice__status", "invoice__currency__code"):
        s = out[j.professional_id]
        s["jobs"] += 1
        if j.status in DONE:
            s["done"] += 1
            if j.completed_at:
                s["turnaround_h"].append((j.completed_at - j.created_at).total_seconds() / 3600)
        elif j.status in LOST:
            s["lost"] += 1
        else:
            s["open"] += 1
        came = j.arrived_at or j.started_at  # GPS check-in when recorded
        if j.scheduled_for and came:
            s["scheduled"] += 1
            if came <= j.scheduled_for + ON_TIME_GRACE:
                s["on_time"] += 1
        if j.disputed_at:
            s["disputes"] += 1
        if j.invoice_id and j.invoice.status == "paid":
            s["billed"] += j.invoice.total or 0
    from apps.care.models import WarrantyClaim
    claims = WarrantyClaim.objects.filter(job__professional_id__in=ids)
    if since:
        claims = claims.filter(created_at__gte=since)
    for row in claims.values("job__professional_id").annotate(n=Count("id")):
        out[row["job__professional_id"]]["claims"] = row["n"]
    reviews = Review.objects.filter(professional_id__in=ids, is_published=True)
    if since:
        reviews = reviews.filter(created_at__gte=since)
    for row in reviews.values("professional_id").annotate(a=Avg("rating"), n=Count("id")):
        out[row["professional_id"]].update(rating=round(row["a"], 1), reviews=row["n"])
    payouts = Payout.objects.filter(professional_id__in=ids).exclude(status=Payout.Status.CANCELLED)
    if since:
        payouts = payouts.filter(created_at__gte=since)
    for row in payouts.values("professional_id", "status", "currency__code").annotate(t=Sum("amount")):
        s = out[row["professional_id"]]
        s["earned"] += row["t"]
        s["currency"] = row["currency__code"]
        s["paid_out" if row["status"] == Payout.Status.PAID else "owed"] += row["t"]
    for s in out.values():
        t = s.pop("turnaround_h")
        s["turnaround_days"] = round(sum(t) / len(t) / 24, 1) if t else None
        s["completion_rate"] = _pct(s["done"], s["done"] + s["lost"])
        s["on_time_rate"] = _pct(s["on_time"], s["scheduled"])
        s["callback_rate"] = _pct(s["claims"] + s["disputes"], s["done"])
        s["score"] = score(s)
    return out


def score(s):
    """A 0–100 summary used only to sort the table. Each part is shown separately, so nobody is judged on this alone."""
    if not s["jobs"]:
        return None
    parts, weights = [], []
    for value, w in ((s["completion_rate"], 3), (s["on_time_rate"], 2),
                     (s["rating"] and s["rating"] * 20, 3),
                     (s["callback_rate"] is not None and max(0, 100 - s["callback_rate"] * 2), 2)):
        if value is not None and value is not False:
            parts.append(value * w)
            weights.append(w)
    return round(sum(parts) / sum(weights)) if weights else None


def monthly(pro, months=6):
    """Jobs done and payouts earned per month for one technician, newest last."""
    today = timezone.localdate()
    keys = []
    y, m = today.year, today.month
    for _ in range(months):
        keys.append((y, m))
        y, m = (y - 1, 12) if m == 1 else (y, m - 1)
    keys.reverse()
    first = timezone.make_aware(timezone.datetime(keys[0][0], keys[0][1], 1))
    done, earned = defaultdict(int), defaultdict(Decimal)
    for j in FieldJob.objects.filter(professional=pro, status__in=DONE, completed_at__gte=first).only("completed_at"):
        d = timezone.localtime(j.completed_at)
        done[(d.year, d.month)] += 1
    for p in Payout.objects.filter(professional=pro, created_at__gte=first).exclude(status=Payout.Status.CANCELLED).only("created_at", "amount"):
        d = timezone.localtime(p.created_at)
        earned[(d.year, d.month)] += p.amount
    import calendar
    return [{"label": f"{calendar.month_abbr[m]} {y}", "done": done[(y, m)], "earned": earned[(y, m)]} for y, m in keys]


def ranked(period="90", profession=None):
    pros = Professional.objects.filter(is_approved=True).select_related("employee")
    if profession:
        pros = pros.filter(Q(profession=profession) | Q(profession="both"))
    pros = list(pros)
    stats = stats_for(pros, period_start(period))
    rows = [{"pro": p, **stats[p.pk]} for p in pros]
    rows.sort(key=lambda r: (r["score"] is None, -(r["score"] or 0), -r["done"]))
    return rows
