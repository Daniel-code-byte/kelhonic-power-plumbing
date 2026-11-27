"""Customer care: public plans and tracking; dashboard claims and plan subscriptions."""
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import get_language, gettext as _

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.utils import get_client_ip, is_rate_limited
from apps.dashboard.forms_helpers import render_form
from apps.dashboard.listing import Filter, build_list

from . import services
from .forms import ActivateForm, ClaimDecisionForm, PlanForm, PlanRequestForm, TrackForm
from .models import MaintenancePlan, PlanSubscription, WarrantyClaim


def _lang():
    return "sw" if (get_language() or "").startswith("sw") else "en"


# ---------------------------------------------------------------------------
# Public
# ---------------------------------------------------------------------------
def plans(request):
    country = request.GET.get("country", "KE").upper()
    qs = MaintenancePlan.objects.filter(is_active=True).select_related("country", "country__currency")
    countries = sorted({p.country for p in qs}, key=lambda c: c.name)
    if countries and country not in {c.code for c in countries}:
        country = countries[0].code
    return render(request, "care/plans.html", {
        "plans": [p for p in qs if p.country.code == country], "countries": countries, "country": country, "lang": _lang(),
        "crumbs": [(_("Maintenance plans"), None)],
    })


def plan_request(request, slug):
    plan = get_object_or_404(MaintenancePlan.objects.select_related("country", "country__currency"), slug=slug, is_active=True)
    form = PlanRequestForm(request.POST or None, plan=plan)
    if request.method == "POST":
        if is_rate_limited(request, "callback"):
            messages.error(request, _("Too many requests from your network. Please try again later, or call us."))
        elif form.is_valid():
            sub = services.request_plan(plan=plan, data={k: v for k, v in form.cleaned_data.items() if k not in ("consent", "website")},
                                        language=_lang(), ip=get_client_ip(request))
            messages.success(request, _("Thank you. Your request %(ref)s has been received. We'll call you to arrange the first visit.")
                             % {"ref": sub.reference})
            return redirect(reverse("care:track") + f"?reference={sub.reference}")
        else:
            messages.error(request, _("Please correct the highlighted fields."))
    return render(request, "care/plan_request.html", {
        "plan": plan, "form": form, "lang": _lang(),
        "crumbs": [(_("Maintenance plans"), reverse("care:plans")), (plan.name_sw if _lang() == "sw" and plan.name_sw else plan.name, None)],
    })


def track(request):
    form = TrackForm(request.GET or None, initial={"reference": request.GET.get("reference", "")})
    result, searched = None, False
    if request.GET.get("phone"):
        searched = True
        if is_rate_limited(request, "receipt_check"):
            messages.error(request, _("Too many lookups from your network. Please try again later."))
        elif form.is_valid():
            result = services.track(form.cleaned_data["reference"], form.cleaned_data["phone"])
    return render(request, "care/track.html", {"form": form, "result": result, "searched": searched,
                                               "crumbs": [(_("Track my request"), None)]})


# ---------------------------------------------------------------------------
# Dashboard: warranty claims
# ---------------------------------------------------------------------------
@dashboard_required(Perm.CUSTOMER_CARE)
def claim_list(request):
    qs = WarrantyClaim.objects.select_related("job", "job__professional", "handled_by")
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "customer_name", "phone", "job__reference"],
                               filters=[Filter("status", "Status", "status", WarrantyClaim.Status.choices, "All statuses")],
                               order=["-created_at"])
    ctx.update({"page_title": "Warranty claims", "page_intro": "Customers report problems with finished work from their job card.",
                "search_placeholder": "Reference, customer or job", "empty_icon": "shield-check",
                "empty_title": "No warranty claims", "empty_text": "Claims appear here when customers report a problem after a job.",
                "crumbs": [("Warranty claims", None)]})
    return render(request, "care/dash/claim_list.html", ctx)


@dashboard_required(Perm.CUSTOMER_CARE)
def claim_detail(request, public_id):
    claim = get_object_or_404(WarrantyClaim.objects.select_related("job", "job__professional", "job__town", "repair_job"),
                              public_id=public_id)
    form = ClaimDecisionForm(initial={"professional": claim.job.professional_id})
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "review":
                claim.status, claim.handled_by = WarrantyClaim.Status.REVIEWING, request.user
                claim.save(update_fields=["status", "handled_by", "updated_at"])
                messages.success(request, "Marked as being reviewed.")
            elif action == "approve":
                form = ClaimDecisionForm(request.POST)
                if form.is_valid():
                    d = form.cleaned_data
                    repair = services.approve_claim(claim, request.user, professional=d.get("professional"),
                                                    scheduled_for=d.get("scheduled_for"), note=d.get("note", ""), request=request)
                    messages.success(request, f"Accepted. Free repair visit {repair.reference} assigned.")
                    return redirect("caredash:claim", public_id=claim.public_id)
                raise ValidationError("Check the form.")
            elif action == "reject":
                services.reject_claim(claim, request.user, request.POST.get("reason", ""), request=request)
                messages.success(request, "Claim closed as not covered.")
            elif action == "resolve":
                services.resolve_claim(claim, request.user, request.POST.get("resolution", "").strip() or "Resolved.", request=request)
                messages.success(request, "Claim resolved.")
            elif action == "note":
                claim.office_notes = (claim.office_notes + f"\n[{timezone.localtime():%d %b %H:%M}] " + request.POST.get("text", "")).strip()
                claim.save(update_fields=["office_notes", "updated_at"])
            return redirect("caredash:claim", public_id=claim.public_id)
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    return render(request, "care/dash/claim_detail.html", {
        "claim": claim, "job": claim.job, "form": form,
        "crumbs": [("Warranty claims", reverse("caredash:claims")), (claim.reference, None)],
    })


# ---------------------------------------------------------------------------
# Dashboard: maintenance plans and subscriptions
# ---------------------------------------------------------------------------
@dashboard_required(Perm.CUSTOMER_CARE)
def plan_admin(request):
    plans_qs = MaintenancePlan.objects.select_related("country").annotate(
        n_active=Count("subscriptions", filter=Q(subscriptions__status="active")))
    qs = PlanSubscription.objects.select_related("plan", "town", "preferred_professional", "current_job")
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "customer_name", "phone"],
                               filters=[Filter("status", "Status", "status", PlanSubscription.Status.choices, "All statuses")],
                               order=["status", "next_visit_on"])
    ctx.update({"page_title": "Maintenance plans", "plans": plans_qs, "today": timezone.localdate(),
                "page_intro": "Plans customers can sign up for on the website, and the customers on them.",
                "search_placeholder": "Reference, customer or phone", "empty_icon": "calendar2-check",
                "empty_title": "No plan customers yet", "empty_text": "Requests from the Maintenance plans page appear here.",
                "can_edit": has_perm(request.user, Perm.MANAGE_CONTENT, Perm.MANAGE_NETWORK),
                "crumbs": [("Maintenance plans", None)]})
    return render(request, "care/dash/plan_admin.html", ctx)


@dashboard_required(Perm.MANAGE_CONTENT, Perm.MANAGE_NETWORK)
def plan_form(request, pk=None):
    plan = get_object_or_404(MaintenancePlan, pk=pk) if pk else None
    form = PlanForm(request.POST or None, instance=plan)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        log_action(AuditLog.Action.UPDATED if plan else AuditLog.Action.CREATED, request=request, obj=obj)
        messages.success(request, f"{obj.name} saved.")
        return redirect("caredash:plans_admin")
    return render_form(request, form, title=f"Edit {plan.name}" if plan else "New maintenance plan", cancel_url=reverse("caredash:plans_admin"),
                       fieldsets=[("Plan", ["name", "country", "trade", "summary", "includes", "visits_per_year", "price_per_year",
                                            "is_active", "order"]), ("Kiswahili", ["name_sw", "summary_sw", "includes_sw"])],
                       crumbs=[("Maintenance plans", reverse("caredash:plans_admin")), (plan.name if plan else "New", None)])


@dashboard_required(Perm.CUSTOMER_CARE)
def subscription_detail(request, public_id):
    sub = get_object_or_404(PlanSubscription.objects.select_related("plan", "plan__country", "town", "invoice", "current_job",
                                                                    "preferred_professional"), public_id=public_id)
    form = ActivateForm(plan=sub.plan, initial={"start_date": timezone.localdate() + timedelta(days=3),
                                                "professional": sub.preferred_professional_id, "bill": True})
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "activate":
                form = ActivateForm(request.POST, plan=sub.plan)
                if form.is_valid():
                    d = form.cleaned_data
                    services.activate(sub, request.user, start_date=d["start_date"], professional=d.get("professional"),
                                      bill=d.get("bill"), request=request)
                    messages.success(request, "Plan activated." + (f" Invoice {sub.invoice.number} issued." if sub.invoice else ""))
                    return redirect("caredash:subscription", public_id=sub.public_id)
                raise ValidationError("Check the form.")
            elif action in ("paused", "cancelled", "active"):
                services.set_status(sub, request.user, action, request=request)
                messages.success(request, f"Plan {sub.get_status_display().lower()}.")
            elif action == "technician":
                from apps.network.models import Professional
                sub.preferred_professional = Professional.objects.filter(pk=request.POST.get("professional"), is_approved=True).first()
                sub.save(update_fields=["preferred_professional", "updated_at"])
                messages.success(request, "Technician saved.")
            elif action == "book":
                job = services.book_visit(sub, request.user, request=request)
                messages.success(request, f"Visit {job.reference} booked for {timezone.localtime(job.scheduled_for):%a %d %b}.")
            return redirect("caredash:subscription", public_id=sub.public_id)
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    from apps.network.models import FieldJob, Professional
    visits = FieldJob.objects.filter(source="plan", customer_phone=sub.phone, description__contains=sub.reference).order_by("-created_at")
    return render(request, "care/dash/subscription.html", {
        "sub": sub, "form": form, "visits": visits, "pros": Professional.objects.filter(is_approved=True).order_by("display_name"),
        "crumbs": [("Maintenance plans", reverse("caredash:plans_admin")), (sub.reference, None)],
    })
