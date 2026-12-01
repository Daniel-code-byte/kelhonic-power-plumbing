"""Public pages for "Request a technician now" (see dispatch.py)."""
import json

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_POST

from apps.core.forms import translate_form
from apps.core.utils import get_client_ip, is_rate_limited, json_for_script

from . import dispatch, services
from .forms import JobRequestForm
from .models import JobOffer, JobRequest


def _crumbs(label):
    return [(_("Find a technician"), reverse("network:find")), (label, None)]


def _form_context(form, rebook_pro=None):
    """Price guides and time-of-day rates for the request form's live estimate."""
    from apps.core.models import CountryConfiguration

    from . import pricing
    from .dispatch import booking_days, slot_bounds
    countries = list(CountryConfiguration.objects.filter(code__in=["KE", "NG"]))
    guides, rates = {}, {}
    days = booking_days()
    for c in countries:
        guides[c.code] = pricing.guides_payload(c)
        slot_rates = {}
        for d, _label in days:
            for n in range(len(settings.REQUEST_NOW["booking_slots"])):
                rule = pricing.rate_at(c, slot_bounds(d, n)[0])
                if rule:
                    slot_rates[f"{d.isoformat()}|{n}"] = pricing.rate_label(rule)
        rates[c.code] = {"now": pricing.rate_label(pricing.rate_at(c)), "slots": slot_rates}
    return {"form": form, "crumbs": _crumbs(_("Request a technician")),
            "offer_seconds": settings.REQUEST_NOW["offer_seconds"],
            "estimates": json_for_script({"guides": guides, "rates": rates}),
            "has_guides": any(guides.values()), "rebook_pro": rebook_pro}


def request_new(request):
    from .models import Professional
    initial = {}
    if request.GET.get("service") in ("electrical", "plumbing"):
        initial["service_type"] = request.GET["service"]
    elif request.GET.get("trade") in ("electrician", "plumber"):
        initial["service_type"] = "electrical" if request.GET["trade"] == "electrician" else "plumbing"
    if request.GET.get("when") == "later":
        initial["when"] = "later"
    if request.GET.get("ref"):
        initial["referral_code"] = request.GET["ref"][:20]
    rebook_pro = None
    rebook_id = request.POST.get("rebook") or request.GET.get("rebook")
    if rebook_id:
        try:
            rebook_pro = Professional.objects.listed().filter(public_id=rebook_id).first()
        except (ValueError, ValidationError):
            rebook_pro = None
        if rebook_pro:
            initial["rebook"] = rebook_pro.public_id
            initial.setdefault("service_type", "plumbing" if rebook_pro.profession == "plumber" else "electrical")
    form = JobRequestForm(request.POST or None, initial=initial)
    translate_form(form)
    if request.method == "POST" and form.is_valid():
        if is_rate_limited(request, "job_request"):
            form.add_error(None, _("Too many requests from this connection. Please call us instead."))
        else:
            d = form.cleaned_data
            from .models import PriceGuide
            guide = PriceGuide.objects.filter(pk=d.get("price_guide"), is_published=True).first() if d.get("price_guide") else None
            try:
                req = dispatch.create_request(
                    service_type=d["service_type"], description=d["description"], customer_name=d["customer_name"],
                    customer_phone=d["customer_phone"], customer_email=d.get("customer_email", ""),
                    lat=d["lat"], lng=d["lng"], accuracy=d.get("acc"), location_detail=d["location_detail"],
                    ip_address=get_client_ip(request) or None, price_guide=guide, slot=d.get("slot"),
                    preferred_professional=rebook_pro, referral_code=d.get("referral_code", ""))
            except ValidationError as e:
                form.add_error(None, " ".join(_(m) for m in e.messages))
            else:
                return redirect(req.get_absolute_url())
    return render(request, "network/request/new.html", _form_context(form, rebook_pro))


def prices(request):
    """Public price guide: typical prices for common jobs, and any night or Sunday rates."""
    from apps.core.models import CountryConfiguration

    from . import pricing
    from .models import RateRule
    countries = []
    for c in CountryConfiguration.objects.filter(code__in=["KE", "NG"]).select_related("currency"):
        rows = pricing.guides(c)
        if rows:
            countries.append({"country": c, "electrical": [g for g in rows if g.service_type == "electrical"],
                              "plumbing": [g for g in rows if g.service_type == "plumbing"],
                              "rates": [r for r in RateRule.objects.filter(is_active=True) if not r.country_id or r.country_id == c.pk]})
    return render(request, "network/prices.html", {
        "price_countries": countries, "label": pricing.guide_label, "note": pricing.guide_note,
        "crumbs": [(_("Prices"), None)],
    })


def _get(token):
    req = JobRequest.objects.select_related("town__region__country", "accepted_by", "field_job").filter(token=token).first()
    if req is None:
        raise Http404
    return req


def _job_card_path(req):
    if req.field_job_id:
        return reverse("network:job_card", args=[services.job_card_token(req.field_job)])
    return ""


def _state(req):
    pending = [o for o in req.offers.all() if o.status == JobOffer.Status.PENDING and o.seconds_left > 0]
    asked_total = req.offers.count()
    return {
        "status": req.status,
        "round": req.round,
        "rounds": len(settings.REQUEST_NOW["radii_km"]),
        "asking": len(pending),
        "asked_total": asked_total,
        "seconds_left": max((o.seconds_left for o in pending), default=0),
        "job_card": _job_card_path(req),
        "technician": req.accepted_by.display_name if req.accepted_by else "",
        "is_booking": req.is_booking,
        "slot": dispatch.slot_text(req),
    }


@never_cache
def request_status(request, token):
    req = dispatch.advance(_get(token))
    if req.status == JobRequest.Status.ACCEPTED and req.field_job_id:
        return redirect(_job_card_path(req))
    from apps.notifications.services import push_enabled
    return render(request, "network/request/status.html", {
        "req": req, "state": _state(req), "crumbs": _crumbs(req.reference),
        "push_key": settings.VAPID_PUBLIC_KEY if push_enabled() else "",
    })


@never_cache
def request_poll(request, token):
    if is_rate_limited(request, "job_request_poll"):
        return JsonResponse({"error": "slow down"}, status=429)
    req = dispatch.advance(_get(token))
    return JsonResponse(_state(req))


@require_POST
def request_cancel(request, token):
    req = _get(token)
    try:
        dispatch.cancel(req, reason="Cancelled by the customer")
        messages.success(request, _("Your request has been cancelled."))
    except ValidationError as e:
        messages.error(request, " ".join(_(m) for m in e.messages))
    return redirect(req.get_absolute_url() if req.status != JobRequest.Status.ACCEPTED else _job_card_path(req) or req.get_absolute_url())


@require_POST
def request_push(request, token):
    """Save the customer's phone-alert subscription for this request only (no account needed)."""
    req = _get(token)
    if req.status in (JobRequest.Status.CANCELLED,):
        return JsonResponse({"ok": False}, status=400)
    try:
        data = json.loads(request.body.decode() or "{}")
        keys = data.get("keys") or {}
        dispatch.save_customer_push(req, data.get("endpoint", ""), keys.get("p256dh", ""), keys.get("auth", ""))
    except (ValueError, ValidationError):
        return JsonResponse({"ok": False}, status=400)
    return JsonResponse({"ok": True})
