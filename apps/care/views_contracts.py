"""Dashboard: commercial maintenance contracts."""
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.dashboard.listing import Filter, build_list
from apps.network.models import FieldJob

from . import contracts as svc
from .forms_contracts import CalloutForm, ContractForm, SiteFormSet
from .models import ContractSite, ServiceContract


@dashboard_required(Perm.MANAGE_CONTRACTS, Perm.VIEW_REPORTS)
def contract_list(request):
    qs = ServiceContract.objects.select_related("client", "client__country__currency").prefetch_related("sites")
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "name", "client__name", "client__organisation"],
                               filters=[Filter("status", "Status", "status", ServiceContract.Status.choices, "All statuses")],
                               order=["-created_at"])
    ctx.update({"page_title": "Maintenance contracts", "crumbs": [("Maintenance contracts", None)],
                "page_intro": "Commercial clients with several sites: routine visits, call-outs with a response time, and regular invoices.",
                "create_url": reverse("contracts:new") if has_perm(request.user, Perm.MANAGE_CONTRACTS) else "",
                "create_label": "New contract", "search_placeholder": "Reference, contract or client", "empty_icon": "building",
                "empty_title": "No contracts yet", "empty_text": "Set up a contract for a school, hospital or estate with its sites."})
    return render(request, "care/contracts/list.html", ctx)


@dashboard_required(Perm.MANAGE_CONTRACTS)
def contract_form(request, public_id=None):
    c = get_object_or_404(ServiceContract, public_id=public_id) if public_id else None
    form = ContractForm(request.POST or None, instance=c)
    sites = SiteFormSet(request.POST or None, instance=c or ServiceContract(), prefix="sites")
    if request.method == "POST" and form.is_valid() and sites.is_valid():
        with transaction.atomic():
            obj = form.save(commit=False)
            if not obj.pk:
                obj.created_by = request.user
            obj.save()
            sites.instance = obj
            sites.save()
        messages.success(request, f"Contract {obj.reference} saved." + (" Activate it when it's signed." if obj.status == "draft" else ""))
        return redirect("contracts:detail", public_id=obj.public_id)
    return render(request, "care/contracts/form.html", {
        "form": form, "sites": sites, "contract": c,
        "crumbs": [("Maintenance contracts", reverse("contracts:list")), (c.reference if c else "New contract", None)]})


@dashboard_required(Perm.MANAGE_CONTRACTS, Perm.VIEW_REPORTS)
def contract_detail(request, public_id):
    c = get_object_or_404(ServiceContract.objects.select_related("client", "default_professional", "account_manager"), public_id=public_id)
    can = has_perm(request.user, Perm.MANAGE_CONTRACTS)
    callout_form = CalloutForm(contract=c, prefix="co")
    if request.method == "POST":
        if not can:
            raise PermissionDenied
        action = request.POST.get("action")
        try:
            if action == "activate":
                svc.activate(c, request.user, request)
                messages.success(request, "Contract active. Visits are booked a week ahead and invoices raised on each billing date.")
            elif action in ("suspended", "ended"):
                svc.set_status(c, action, request.user, request)
                messages.success(request, f"Contract {action}.")
            elif action == "bill":
                inv = svc.bill(c, request.user, request)
                messages.success(request, f"Invoice {inv.number} issued.")
            elif action == "visit":
                site = get_object_or_404(ContractSite, pk=request.POST.get("site"), contract=c)
                job = svc.book_visit(site, request.user, request)
                messages.success(request, f"Visit {job.reference} booked for {site.name}.")
            elif action == "callout":
                callout_form = CalloutForm(request.POST, contract=c, prefix="co")
                if callout_form.is_valid():
                    job = svc.log_callout(callout_form.cleaned_data["site"], callout_form.cleaned_data["problem"], request.user, request)
                    messages.success(request, f"Call-out {job.reference} sent to {job.professional.display_name}.")
                    return redirect("contracts:detail", public_id=c.public_id)
                raise ValidationError("Choose the site and describe the fault.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        return redirect("contracts:detail", public_id=c.public_id)
    jobs = FieldJob.objects.filter(contract_site__contract=c).select_related("contract_site", "professional").order_by("-created_at")[:30]
    return render(request, "care/contracts/detail.html", {
        "c": c, "sites": c.sites.select_related("town", "professional"), "jobs": jobs, "sla": svc.sla_stats(c),
        "runs": c.billing_runs.select_related("invoice", "invoice__currency")[:24], "callout_form": callout_form, "can_manage": can,
        "crumbs": [("Maintenance contracts", reverse("contracts:list")), (c.reference, None)]})
