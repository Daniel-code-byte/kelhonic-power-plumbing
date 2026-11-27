from django.urls import reverse
from django.contrib import messages
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_http_methods

from apps.accounts.permissions import Perm, dashboard_required
from apps.core.forms import translate_form
from apps.core.utils import is_rate_limited
from apps.dashboard.listing import Filter, build_list

from . import services
from .forms import CloseRequestForm, DataRequestForm
from .models import DataRequest


# ------------------------------------------------------------------------------------------- public
@require_http_methods(["GET", "POST"])
def data_request(request):
    initial = {}
    if request.user.is_authenticated and getattr(request.user, "user_type", "") == "client":
        initial = {"full_name": request.user.get_full_name(), "email": request.user.email, "kind": request.GET.get("kind", "")}
    elif request.GET.get("kind") in DataRequest.Kind.values:
        initial = {"kind": request.GET["kind"]}
    form = DataRequestForm(request.POST or None, initial=initial)
    translate_form(form)
    if request.method == "POST" and form.is_valid():
        if is_rate_limited(request, "data_request"):
            messages.error(request, _("Too many requests from this connection. Please try again later."))
        else:
            d = form.cleaned_data
            services.create_request(kind=d["kind"], full_name=d["full_name"], email=d["email"], phone=d["phone"],
                                    details=d["details"], request=request)
            return redirect("privacy:request_sent")
    return render(request, "privacy/request.html", {"form": form, "days": __import__("django.conf").conf.settings.DATA_REQUEST_DAYS,
                                                    "crumbs": [(_("Privacy policy"), reverse("website:privacy")), (_("Your data"), None)]})


def request_sent(request):
    return render(request, "privacy/request_sent.html", {"crumbs": [(_("Your data"), None)]})


def request_verify(request, token):
    dr = services.verify(token)
    if dr is None:
        return render(request, "privacy/request_verify.html", {"dr": None}, status=400)
    return render(request, "privacy/request_verify.html", {"dr": dr})


@csrf_exempt   # RFC 8058 one-click unsubscribe from mail apps posts without a CSRF token; it only ever opts OUT
@require_http_methods(["GET", "POST"])
def unsubscribe(request, token):
    email = services.email_from_token(token)
    if not email:
        raise Http404
    if request.method == "POST":
        services.opt_out(email, source="one-click" if "List-Unsubscribe" in request.POST else "link")
        if "List-Unsubscribe" in request.POST:
            return HttpResponse("Unsubscribed", content_type="text/plain")
        return render(request, "privacy/unsubscribe.html", {"email": email, "done": True})
    return render(request, "privacy/unsubscribe.html", {"email": email, "done": services.opted_out(email)})


# ------------------------------------------------------------------------------------------- dashboard
@dashboard_required(Perm.MANAGE_PRIVACY)
def dash_list(request):
    qs = DataRequest.objects.exclude(status=DataRequest.Status.UNVERIFIED)
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "full_name", "email", "phone"],
                               filters=[Filter("status", "Status", "status", DataRequest.Status.choices),
                                        Filter("kind", "Type", "kind", DataRequest.Kind.choices)],
                               date_field="created_at", order=("due_on", "-created_at"))
    ctx.update({"page_title": "Data requests",
                "page_intro": "People asking to see, correct or delete their data, or to stop it being used. Deadlines come "
                              "from the Kenya Data Protection (General) Regulations 2021 and start when the person confirms "
                              "their email."})
    return render(request, "privacy/dash/list.html", ctx)


@dashboard_required(Perm.MANAGE_PRIVACY)
def dash_detail(request, public_id):
    dr = get_object_or_404(DataRequest, public_id=public_id)
    form = CloseRequestForm(request.POST or None)
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "start" and dr.status == DataRequest.Status.OPEN:
            dr.status, dr.handled_by = DataRequest.Status.IN_PROGRESS, request.user
            dr.save(update_fields=["status", "handled_by", "updated_at"])
            return redirect("privacy_dash:detail", public_id=public_id)
        if action == "export":
            resp = HttpResponse(services.export(dr.email, dr.phone), content_type="application/json")
            resp["Content-Disposition"] = f'attachment; filename="{dr.reference}-data.json"'
            return resp
        if action == "anonymise" and dr.kind == DataRequest.Kind.DELETION and request.POST.get("confirm") == dr.reference:
            done, kept = services.anonymise(dr.email, dr.phone, request.user)
            summary = "\n".join(["Removed:"] + (done or ["nothing to remove"]) + ([""] + ["Kept (legal reasons):"] + kept if kept else []))
            dr.outcome = summary
            dr.save(update_fields=["outcome", "updated_at"])
            messages.success(request, "Personal details removed where the law allows. Review the message below, then close the request.")
            return redirect("privacy_dash:detail", public_id=public_id)
        if action == "close" and form.is_valid():
            services.close(dr, request.user, status=form.cleaned_data["status"], outcome=form.cleaned_data["outcome"])
            messages.success(request, "Request closed and the person was emailed.")
            return redirect("privacy_dash:list")
    if not form.is_bound and dr.outcome:
        form = CloseRequestForm(initial={"outcome": dr.outcome})
    found = services.find(dr.email, dr.phone)
    return render(request, "privacy/dash/detail.html", {"dr": dr, "form": form, "found": found,
                                                         "crumbs": [("Data requests", "privacy_dash:list"), (dr.reference, None)]})
