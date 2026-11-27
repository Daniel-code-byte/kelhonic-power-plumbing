"""
Town pages for local search ("Electricians in Kitengela", "Plumbers in Maralal").

A page exists only where at least one verified, listed technician of that trade
covers the town, so every page has real technicians on it and none are empty
doorway pages. Coverage is cached for ten minutes.
"""
from django.core.cache import cache
from django.utils.translation import gettext_lazy as _

from .models import Professional, Town, haversine_km

TRADES = {
    "electricians": {"profession": "electrician", "codes": ("electrician", "both"), "service": "electrical",
                     "categories": ("electrical", "power"), "singular": _("electrician"), "plural": _("Electricians")},
    "plumbers": {"profession": "plumber", "codes": ("plumber", "both"), "service": "plumbing",
                 "categories": ("plumbing", "drainage"), "singular": _("plumber"), "plural": _("Plumbers")},
}
CACHE_KEY = "kp-town-coverage-v1"


def coverage():
    """{trade_key: {town_id: technicians_covering}} for every listed technician's service areas."""
    data = cache.get(CACHE_KEY)
    if data is not None:
        return data
    data = {k: {} for k in TRADES}
    towns = list(Town.objects.only("id", "latitude", "longitude"))
    pros = Professional.objects.listed().prefetch_related("areas__town")
    for p in pros:
        trades = [k for k, t in TRADES.items() if p.profession in t["codes"]]
        if not trades:
            continue
        covered = set()
        for area in p.areas.all():
            centre = area.town.point
            for t in towns:
                if t.id not in covered and haversine_km(centre, t.point) <= area.radius_km:
                    covered.add(t.id)
        for k in trades:
            for tid in covered:
                data[k][tid] = data[k].get(tid, 0) + 1
    cache.set(CACHE_KEY, data, 600)
    return data


def clear():
    cache.delete(CACHE_KEY)


def covered_towns(trade_key):
    ids = coverage().get(trade_key, {})
    return Town.objects.filter(id__in=list(ids)).select_related("region__country").order_by("region__country__name", "region__name", "name")


def is_covered(trade_key, town):
    return town.id in coverage().get(trade_key, {})


def nearby(trade_key, town, limit=8):
    ids = set(coverage().get(trade_key, {})) - {town.id}
    others = Town.objects.filter(id__in=ids, region__country_id=town.region.country_id).select_related("region")
    return sorted(others, key=lambda t: haversine_km(town.point, t.point))[:limit]
