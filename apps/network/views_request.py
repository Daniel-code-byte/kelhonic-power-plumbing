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
from apps.core.utils import get_client_ip, is_rate_limited

from . import dispatch, services
from .forms import JobRequestForm
from .models import JobOffer, JobRequest


def _crumbs(label):
    return [(_("Find a technician"), reverse("network:find")), (label, None)]


def request_new(request):
    initial = {}
    if request.GET.get("service") in ("electrical", "plumbing"):
        initial["service_type"] = request.GET["service"]
    elif request.GET.get("trade") in ("electrician", "plumber"):
        initial["service_type"] = "electrical" if request.GET["trade"] == "electrician" else "plumbing"
    form = JobRequestForm(request.POST or None, initial=initial)
    translate_form(form)
    if request.method == "POST" and form.is_valid():
        if is_rate_limited(request, "job_request"):
            form.add_error(None, _("Too many requests from this connection. Please call us instead."))
        else:
            d = form.cleaned_data
            try:
                req = dispatch.create_request(
                    service_type=d["service_type"], description=d["description"], customer_name=d["customer_name"],
                    customer_phone=d["customer_phone"], customer_email=d.get("customer_email", ""),
                    lat=d["lat"], lng=d["lng"], accuracy=d.get("acc"), location_detail=d["location_detail"],
                    ip_address=get_client_ip(request) or None)
            except ValidationError as e:
                form.add_error(None, " ".join(_(m) for m in e.messages))
            else:
                return redirect(req.get_absolute_url())
    return render(request, "network/request/new.html", {"form": form, "crumbs": _crumbs(_("Request a technician now")),
                                                        "offer_seconds": settings.REQUEST_NOW["offer_seconds"]})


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
