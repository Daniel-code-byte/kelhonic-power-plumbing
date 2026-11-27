from datetime import timedelta

from django.db.models import Count
from django.shortcuts import render
from django.utils import timezone

from apps.accounts.permissions import Perm, dashboard_required

from .models import Conversion, PageView

PERIODS = [("7", "Last 7 days"), ("30", "Last 30 days"), ("90", "Last 90 days"), ("365", "Last 12 months")]


@dashboard_required(Perm.VIEW_ANALYTICS)
def visitors(request):
    period = request.GET.get("period", "30")
    period = period if period in dict(PERIODS) else "30"
    days = int(period)
    start = timezone.localdate() - timedelta(days=days - 1)
    views = PageView.objects.filter(day__gte=start)
    convs = Conversion.objects.filter(day__gte=start)
    visits = views.values("day", "visitor").distinct().count()          # one visit = one visitor on one day
    n_conv = convs.count()
    converted_visits = convs.exclude(visitor="").values("day", "visitor").distinct().count()

    daily_v = dict(views.values_list("day").annotate(n=Count("visitor", distinct=True)))
    daily_c = dict(convs.values_list("day").annotate(n=Count("id")))
    labels, series_v, series_c = [], [], []
    for i in range(days):
        d = start + timedelta(days=i)
        labels.append(d.strftime("%d %b"))
        series_v.append(daily_v.get(d, 0))
        series_c.append(daily_c.get(d, 0))

    def by(field, qs=views, extra=None):
        rows = list(qs.values(field).annotate(views=Count("id"), visitors=Count("visitor", distinct=True)).order_by("-visitors")[:12])
        return rows

    entries = list(views.filter(is_entry=True).values("path").annotate(visits=Count("id")).order_by("-visits")[:15])
    conv_by_entry = dict(convs.exclude(entry_path="").values_list("entry_path").annotate(n=Count("id")))
    for e in entries:
        e["conversions"] = conv_by_entry.get(e["path"], 0)
        e["rate"] = round(e["conversions"] * 100 / e["visits"], 1) if e["visits"] else 0
    sources = list(views.filter(is_entry=True).values("source").annotate(visits=Count("id")).order_by("-visits"))
    conv_by_source = dict(convs.exclude(source="").values_list("source").annotate(n=Count("id")))
    label = dict(PageView.Source.choices)
    for s in sources:
        s["label"] = label.get(s["source"], s["source"])
        s["conversions"] = conv_by_source.get(s["source"], 0)
        s["rate"] = round(s["conversions"] * 100 / s["visits"], 1) if s["visits"] else 0
    kinds = [{"label": dict(Conversion.Kind.choices).get(r["kind"], r["kind"]), "n": r["n"]}
             for r in convs.values("kind").annotate(n=Count("id")).order_by("-n")]
    devices = [{"label": dict(PageView.Device.choices).get(r["device"]), "n": r["n"]}
               for r in views.filter(is_entry=True).values("device").annotate(n=Count("id")).order_by("-n")]
    referrers = list(views.filter(is_entry=True).exclude(referrer_host="").values("referrer_host").annotate(n=Count("id")).order_by("-n")[:10])
    campaigns = list(convs.exclude(utm_campaign="").values("utm_campaign").annotate(n=Count("id")).order_by("-n")[:10])
    return render(request, "visitors/dashboard.html", {
        "period": period, "periods": PERIODS, "visits": visits, "pageviews": views.count(), "conversions": n_conv,
        "rate": round(converted_visits * 100 / visits, 1) if visits else None,
        "sw_share": round(views.filter(lang="sw").count() * 100 / views.count()) if views.exists() else None,
        "pages": by("path"), "entries": entries, "sources": sources, "kinds": kinds, "devices": devices,
        "referrers": referrers, "campaigns": campaigns, "max_device": max([d["n"] for d in devices] or [1]),
        "max_kind": max([k["n"] for k in kinds] or [1]),
        "chart": {"labels": labels, "visits": series_v, "conversions": series_c} if visits else None,
        "crumbs": [("Website visitors", None)],
    })
