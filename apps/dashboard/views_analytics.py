from django.shortcuts import render
from django.utils import timezone

from apps.accounts.permissions import Perm, dashboard_required
from apps.core.models import CountryConfiguration

from . import business


@dashboard_required(Perm.VIEW_ANALYTICS)
def analytics(request):
    period = request.GET.get("period", "12")
    if period not in dict(business.PERIODS):
        period = "12"
    countries = list(CountryConfiguration.objects.filter(is_active=True).order_by("name"))
    country = request.GET.get("country", "")
    if country not in {c.code for c in countries}:
        country = ""
    data = business.build(int(period), country)
    for _, t in data["turnaround"]:
        t["label"] = business.fmt_hours(t["median_h"])
    from apps.network.performance import ranked
    top = [r for r in ranked("90") if r["jobs"]][:5]
    return render(request, "dashboard/analytics.html", {
        **data, "period": period, "periods": business.PERIODS, "countries": countries, "country": country, "top": top,
        "generated": timezone.localtime(), "crumbs": [("Business analytics", None)]})
