"""Public pages: request a call back, and the confirmation that follows."""
from django.contrib import messages
from django.shortcuts import redirect, render
from django.utils.translation import get_language, gettext as _

from apps.core.models import CountryConfiguration
from apps.core.utils import get_client_ip, is_rate_limited

from . import hours
from .forms import CallbackForm
from .models import CallbackRequest
from .services import create_request

SESSION_KEY = "callback_reference"


def request_callback(request):
    lang = "sw" if (get_language() or "").startswith("sw") else "en"
    initial = {}
    if request.GET.get("topic") in CallbackRequest.Topic.values:
        initial["topic"] = request.GET["topic"]
    form = CallbackForm(request.POST or None, initial=initial)
    if request.method == "POST":
        if is_rate_limited(request, "callback"):
            messages.error(request, _("Too many requests from your network. Please try again later, or call us."))
        elif form.is_valid():
            d = form.cleaned_data
            req, _created = create_request(
                full_name=d["full_name"], phone=d["phone"], country=d["country"], topic=d["topic"],
                preferred_time=d["preferred_time"], message=d.get("message", ""), email=d.get("email", ""),
                location=d.get("location", ""), language=lang, source=CallbackRequest.Source.WEBSITE,
                ip=get_client_ip(request),
            )
            request.session[SESSION_KEY] = req.reference
            return redirect("callcenter:received")
        else:
            messages.error(request, _("Please correct the highlighted fields."))
    return render(request, "callcenter/request.html", {
        "form": form, "open_now": hours.is_open(), "crumbs": [(_("Request a call back"), None)],
        "countries": CountryConfiguration.objects.active(),
    })


def received(request):
    reference = request.session.pop(SESSION_KEY, None)
    req = CallbackRequest.objects.filter(reference=reference).first() if reference else None
    if not req:
        return redirect("callcenter:request")
    lang = "sw" if (get_language() or "").startswith("sw") else "en"
    return render(request, "callcenter/received.html", {"req": req, "promise": hours.promise(req, lang)})
