import json

from apps.core.utils import json_for_script
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils.translation import gettext as _

from apps.core.models import WebsiteSetting
from apps.services.models import ServiceCategory

from . import areas, services
from .models import Town


def town_url(trade, town):
    return reverse(f"network:town_{trade}", args=[town.slug])


def areas_index(request):
    groups = []
    for key, t in areas.TRADES.items():
        towns = list(areas.covered_towns(key))
        by_region = {}
        for town in towns:
            town.page_url = town_url(key, town)
            by_region.setdefault((town.region.country.name, town.region.name), []).append(town)
        groups.append({"key": key, "label": t["plural"], "regions": sorted(by_region.items()), "count": len(towns)})
    return render(request, "network/areas.html", {"groups": groups, "crumbs": [(_("Areas we serve"), None)]})


def town_page(request, trade, slug):
    t = areas.TRADES.get(trade)
    if not t:
        raise Http404
    town = get_object_or_404(Town.objects.select_related("region__country"), slug=slug)
    if not areas.is_covered(trade, town):
        raise Http404
    site = WebsiteSetting.load()
    results = services.search(profession=t["profession"], point=town.point, radius_km=site.max_search_radius_km,
                              country=town.region.country)
    if not results:
        raise Http404
    available = sum(1 for r in results if r["status"] == "available")
    cats = [c for c in ServiceCategory.objects.active().prefetch_related("services")
            if any(k in c.slug for k in t["categories"])]
    nearby = areas.nearby(trade, town)
    for n in nearby:
        n.page_url = town_url(trade, n)
    other_trade = "plumbers" if trade == "electricians" else "electricians"
    other_url = town_url(other_trade, town) if areas.is_covered(other_trade, town) else ""
    find_url = reverse("network:find") + f"?trade={t['profession']}&town={town.pk}&country={town.region.country.code}"
    title = _("%(trade)s in %(town)s") % {"trade": t["plural"], "town": town.name}
    faqs = [
        (_("How quickly can a technician get to %(town)s?") % {"town": town.name},
         _("Technicians marked “Available now” can usually come the same day. Call or WhatsApp them from this page, or ask us to call you back.")),
        (_("How much will the job cost?") % {},
         _("The technician checks the job first and sends a price. Kelhonic's office approves it and sends you an invoice before work starts, so you know the full cost up front.")),
        (_("How do I pay?") % {},
         _("Only through your Kelhonic invoice or payment link: card, bank or mobile money. Our technicians never collect cash or mobile money directly.")),
        (_("Are the technicians verified?") % {},
         _("Every technician listed is a Kelhonic employee whose identity and qualifications have been checked by our office.")),
    ]
    schema = [
        {"@context": "https://schema.org", "@type": "Service", "name": title,
         "serviceType": t["service"].title() + " services", "areaServed": {"@type": "Place", "name": f"{town.name}, {town.region.name}",
         "geo": {"@type": "GeoCoordinates", "latitude": float(town.latitude), "longitude": float(town.longitude)}},
         "provider": {"@type": "Organization", "name": site.company_name, "telephone": site.primary_phone, "url": request.build_absolute_uri("/")}},
        {"@context": "https://schema.org", "@type": "FAQPage", "mainEntity": [
            {"@type": "Question", "name": str(q), "acceptedAnswer": {"@type": "Answer", "text": str(a)}} for q, a in faqs]},
        {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": _("Home"), "item": request.build_absolute_uri(reverse("website:home"))},
            {"@type": "ListItem", "position": 2, "name": _("Areas we serve"), "item": request.build_absolute_uri(reverse("network:areas"))},
            {"@type": "ListItem", "position": 3, "name": title, "item": request.build_absolute_uri(request.path)}]},
    ]
    return render(request, "network/town.html", {
        "trade": trade, "t": t, "town": town, "results": results[:12], "total": len(results), "available": available,
        "cats": cats, "nearby": nearby, "other_url": other_url, "other_trade": other_trade, "find_url": find_url,
        "title": title, "faqs": faqs, "schema": json_for_script(schema),
        "crumbs": [(_("Areas we serve"), reverse("network:areas")), (title, None)],
    })
