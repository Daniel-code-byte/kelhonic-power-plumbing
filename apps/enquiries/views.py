from django.utils.translation import gettext as _
from django.contrib import messages
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods

from apps.core.utils import is_rate_limited
from apps.services.models import ServiceCategory

from .forms import QuoteRequestForm
from .services import submit_quote_request

SESSION_KEY = "last_enquiry_reference"


@require_http_methods(["GET", "POST"])
def request_quote(request):
    if request.method == "POST":
        form = QuoteRequestForm(request.POST, request.FILES)
        if is_rate_limited(request, "enquiry"):
            messages.error(request, _("Too many submissions from your network. Please try again later or contact us directly."))
        elif form.is_valid():
            enquiry = submit_quote_request(form, request)
            request.session[SESSION_KEY] = enquiry.reference
            return redirect("enquiries:received")
        else:
            messages.error(request, _("Please correct the highlighted fields and submit again."))
    else:
        initial = {}
        service = request.GET.get("service")
        if service:
            match = ServiceCategory.objects.active().filter(slug=service).first()
            if match:
                initial["service"] = match.pk
        project_type = request.GET.get("type")
        if project_type in dict(QuoteRequestForm.base_fields["project_type"].choices):
            initial["project_type"] = project_type
        form = QuoteRequestForm(initial=initial)
    return render(request, "website/request_quote.html", {"form": form, "crumbs": [("Request a Quote", None)]})


def request_received(request):
    reference = request.session.pop(SESSION_KEY, None)
    if not reference:
        return redirect("enquiries:request")
    return render(request, "website/request_received.html", {"reference": reference})
