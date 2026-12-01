"""
Upfront prices and time-of-day rates.

* PriceGuide rows give customers a typical range for common jobs before they ask for a technician. The final
  price is still set by the technician on site and approved by the office; the range is shown as a guide.
* RateRule rows add a percentage at certain times (night, Sunday). The customer sees the rate before confirming,
  it's saved on their request, and it is added as its own line when the technician sends the price.
"""
from decimal import ROUND_HALF_UP, Decimal

from django.utils import timezone
from django.utils.translation import get_language

from .models import PriceGuide, RateRule


def _sw():
    return (get_language() or "").startswith("sw")


def guides(country, service_type=None):
    qs = PriceGuide.objects.filter(country=country, is_published=True).select_related("country__currency")
    if service_type:
        qs = qs.filter(service_type=service_type)
    return list(qs)


def guide_label(g):
    return (g.task_sw if _sw() and g.task_sw else g.task)


def guide_note(g):
    return (g.note_sw if _sw() and g.note_sw else g.note)


def guides_payload(country):
    """For the request form's live estimate (JSON)."""
    return [{"id": g.pk, "service": g.service_type, "task": guide_label(g), "range": g.price_range,
             "note": guide_note(g), "min": str(g.min_price), "max": str(g.max_price)} for g in guides(country)]


def rate_at(country, when=None):
    """The highest active rate that applies at `when` (local time), or None. Rates don't stack."""
    when = timezone.localtime(when or timezone.now())
    best = None
    for r in RateRule.objects.filter(is_active=True):
        if r.country_id and country and r.country_id != country.pk:
            continue
        if r.applies(when) and (best is None or r.percent > best.percent):
            best = r
    return best


def pct(value):
    """30.00 -> '30', 12.50 -> '12.5'."""
    d = Decimal(value).normalize()
    return f"{d:f}"


def rate_label(rule):
    if not rule:
        return ""
    name = rule.name_sw if _sw() and rule.name_sw else rule.name
    return f"{name} +{pct(rule.percent)}%"


def with_rate(amount, percent):
    if not percent:
        return amount
    return (Decimal(amount) * (Decimal("100") + Decimal(percent)) / Decimal("100")).quantize(Decimal("1"), ROUND_HALF_UP)


def surcharge_line(items, percent, label):
    """An extra priced line for the time-of-day rate, worked out on the technician's lines."""
    if not percent or not items:
        return None
    base = sum((Decimal(q) * Decimal(p) for _, q, _, p in items), Decimal("0"))
    amount = (base * Decimal(percent) / Decimal("100")).quantize(Decimal("0.01"), ROUND_HALF_UP)
    if amount <= 0:
        return None
    return (f"{label or 'Time-of-day rate'} (+{pct(percent)}% as agreed when booking)", Decimal("1"), "lot", amount)


# Starting prices for a new site. They are saved unpublished: the owner reviews and publishes them in the dashboard.
DEFAULT_GUIDES = {
    "KE": [
        ("electrical", "Find and fix a power fault", "Kutafuta na kurekebisha hitilafu ya umeme", 1500, 4000, "Labour; parts extra"),
        ("electrical", "Replace a socket or switch", "Kubadilisha soketi au swichi", 800, 1500, "Per point, plus the socket or switch"),
        ("electrical", "Install a light fitting", "Kufunga taa", 800, 2000, "Per fitting"),
        ("electrical", "Install or replace a water heater (instant shower)", "Kufunga hita ya maji ya bafu", 1500, 3000, "Labour; heater extra"),
        ("electrical", "Wiring a new room", "Kuweka nyaya chumba kipya", 8000, 20000, "Depends on points and materials"),
        ("electrical", "Solar or backup power check", "Ukaguzi wa sola au umeme wa akiba", 2500, 5000, ""),
        ("plumbing", "Fix a leaking tap or pipe", "Kurekebisha bomba linalovuja", 800, 2500, "Labour; parts extra"),
        ("plumbing", "Unblock a sink or drain", "Kuzibua sinki au mfereji", 1500, 4000, ""),
        ("plumbing", "Fix or replace a toilet cistern", "Kurekebisha au kubadilisha tanki la choo", 1500, 3500, "Labour; parts extra"),
        ("plumbing", "Install a water tank or pump", "Kufunga tanki la maji au pampu", 4000, 12000, "Labour; tank or pump extra"),
        ("plumbing", "Install a shower or bathroom fittings", "Kufunga bafu au vifaa vya bafu", 2500, 8000, ""),
    ],
    "NG": [
        ("electrical", "Find and fix a power fault", "", 10000, 30000, "Labour; parts extra"),
        ("electrical", "Replace a socket or switch", "", 5000, 10000, "Per point, plus the socket or switch"),
        ("electrical", "Install a light fitting", "", 5000, 12000, "Per fitting"),
        ("electrical", "Inverter or solar check", "", 15000, 35000, ""),
        ("plumbing", "Fix a leaking tap or pipe", "", 5000, 15000, "Labour; parts extra"),
        ("plumbing", "Unblock a sink or drain", "", 10000, 25000, ""),
        ("plumbing", "Install a water tank or pump", "", 25000, 70000, "Labour; tank or pump extra"),
    ],
}
DEFAULT_RATES = [
    ("Night rate", "Bei ya usiku", Decimal("30"), "0,1,2,3,4,5,6", "20:00", "06:00"),
    ("Sunday rate", "Bei ya Jumapili", Decimal("20"), "6", "06:00", "20:00"),
]


def load_defaults():
    """Unpublished starting prices and inactive rates, only where there are none yet."""
    from datetime import time

    from apps.core.models import CountryConfiguration
    made = 0
    for code, rows in DEFAULT_GUIDES.items():
        country = CountryConfiguration.objects.filter(code=code).first()
        if not country or PriceGuide.objects.filter(country=country).exists():
            continue
        for n, (svc, task, task_sw, lo, hi, note) in enumerate(rows):
            PriceGuide.objects.create(country=country, service_type=svc, task=task, task_sw=task_sw, min_price=lo,
                                      max_price=hi, note=note, order=n, is_published=False)
            made += 1
    if not RateRule.objects.exists():
        for name, name_sw, pct, days, start, end in DEFAULT_RATES:
            h1, m1 = map(int, start.split(":"))
            h2, m2 = map(int, end.split(":"))
            RateRule.objects.create(name=name, name_sw=name_sw, percent=pct, days=days,
                                    start_time=time(h1, m1), end_time=time(h2, m2), is_active=False)
            made += 1
    return made
