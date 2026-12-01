"""Dashboard screens for the technician network: the technician's own field page and the office controls."""
from datetime import timedelta
from urllib.parse import quote

from django.conf import settings
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.models import WebsiteSetting
from apps.dashboard.forms_helpers import render_form
from apps.dashboard.listing import Filter, build_list

from . import services
from .forms import (ApproveJobForm, CompletionForm, FieldJobForm, JobLineFormSet, PayoutPaidForm, ProfessionalForm,
                    ServiceAreaFormSet, TownForm, lines_from)
from .models import FieldJob, FieldJobItem, JobUpdate, PaymentReport, Payout, Professional, ReceiptCheck, Region, Town


def _my_pro(request):
    emp = getattr(request.user, "employee", None)
    return getattr(emp, "professional", None) if emp else None


def pay_link_url(job):
    from apps.invoices.services import pay_link
    return settings.SITE_URL.rstrip("/") + pay_link(job.invoice) if job.invoice else ""


def whatsapp_pay_message(job):
    link = pay_link_url(job)
    inv = job.invoice
    text = (f"Hello {job.customer_name.split()[0]}, this is Kelhonic Power & Plumbing. Your job {job.reference} has been approved. "
            f"Amount: {inv.currency.code} {inv.total:,.2f} (invoice {inv.number}). Pay securely here: {link} — "
            "Please pay only through this link. Our technicians never collect cash. You'll get an official receipt straight away.")
    digits = "".join(c for c in job.customer_phone if c.isdigit())
    if digits.startswith("0"):
        digits = ("254" if job.town.region.country.code == "KE" else "234") + digits[1:]
    return f"https://wa.me/{digits}?text={quote(text)}"


# ---------------------------------------------------------------------------
# Technician: field page (mobile first)
# ---------------------------------------------------------------------------
@dashboard_required(Perm.FIELD_WORK)
def field_home(request):
    pro = _my_pro(request)
    if pro is None:
        return render(request, "network/dash/field_none.html", {"crumbs": [("My field work", None)]})
    jobs = pro.jobs.select_related("invoice", "town").order_by("-created_at")
    open_jobs = [j for j in jobs if j.status in ("assigned", "logged", "approved", "paid", "in_progress", "completed")][:20]
    now = timezone.now()
    upcoming = pro.jobs.filter(scheduled_for__gte=now - timedelta(hours=3), scheduled_for__lte=now + timedelta(days=14)).exclude(
        status__in=["completed", "confirmed", "rejected", "cancelled"]).select_related("town").order_by("scheduled_for")[:10]
    earnings_pending = sum((p.amount for p in pro.payouts.filter(status="pending")), 0)
    return render(request, "network/dash/field_home.html", {
        "pro": pro, "status": pro.live_status, "expires": pro.status_expires_at, "open_jobs": open_jobs, "upcoming": upcoming,
        "pending_quals": pro.qualifications.filter(status="pending").count(),
        "recent": [j for j in jobs if j.status in ("confirmed", "rejected", "cancelled")][:10],
        "payouts": pro.payouts.select_related("job", "currency")[:10], "earnings_pending": earnings_pending,
        "expiry_hours": Professional.expiry_hours(), "crumbs": [("My field work", None)],
    })


@require_POST
@dashboard_required(Perm.FIELD_WORK)
def field_status(request):
    pro = _my_pro(request)
    status = request.POST.get("status")
    if pro is None or status not in dict(Professional.Status.choices):
        raise PermissionDenied
    pro.set_status(status)
    messages.success(request, f"You're now shown as {pro.get_status_display()}." +
                     ("" if status == "offline" else f" This lasts {Professional.expiry_hours()} hours unless you confirm again."))
    return redirect("netdash:field")


@dashboard_required(Perm.FIELD_WORK)
def field_job_new(request):
    pro = _my_pro(request)
    if pro is None:
        raise PermissionDenied
    form = FieldJobForm(request.POST or None, professional=pro)
    lines = JobLineFormSet(request.POST or None, prefix="lines")
    if request.method == "POST" and form.is_valid() and lines.is_valid():
        items = lines_from(lines)
        if not items:
            messages.error(request, "Add at least one priced line so the office can approve the quotation.")
        else:
            with transaction.atomic():
                job = form.save(commit=False)
                job.professional = pro
                job.save()
                FieldJobItem.objects.bulk_create([FieldJobItem(job=job, description=d, quantity=q, unit=u, unit_price=p, order=n)
                                                  for n, (d, q, u, p) in enumerate(items)])
                log_action(AuditLog.Action.CREATED, request=request, obj=job, details={"total": str(job.proposed_total)})
            from apps.accounts.models import Role
            from apps.notifications.models import Notification
            from apps.notifications.services import notify_roles
            notify_roles([Role.OPERATIONS_MANAGER, Role.MANAGING_DIRECTOR], category=Notification.Category.QUOTATION,
                         title=f"New field job to approve: {job.reference}",
                         message=f"{pro.display_name} · {job.customer_name} · {job.town.name} · {job.currency.code} {job.proposed_total:,.2f}",
                         link=reverse("netdash:job", args=[job.public_id]))
            messages.success(request, f"Job {job.reference} sent to the office for approval. Don't start work until payment shows as received.")
            return redirect("netdash:field_job", public_id=job.public_id)
    return render(request, "network/dash/field_job_form.html", {"form": form, "lines": lines, "pro": pro,
                                                                "crumbs": [("My field work", reverse("netdash:field")), ("Log a job", None)]})


@dashboard_required(Perm.FIELD_WORK)
def field_job(request, public_id):
    pro = _my_pro(request)
    job = get_object_or_404(FieldJob.objects.select_related("invoice", "town__region__country", "professional"), public_id=public_id)
    if pro is None or job.professional_id != pro.pk:
        raise PermissionDenied
    from .forms import AssessmentForm, JobUpdateForm
    form = CompletionForm()
    upd_form = JobUpdateForm()
    assess = AssessmentForm(initial={"assessment": job.assessment})
    lines = JobLineFormSet(prefix="lines")
    if request.method == "POST":
        from . import offline
        action = request.POST.get("action", "complete")
        previous = offline.already_done(request)
        if previous is not None:   # the phone sent this saved action before; don't record it twice
            if offline.is_replay(request):
                return JsonResponse(previous, status=200 if previous.get("ok") else 409)
            return redirect("netdash:field_job", public_id=job.public_id)
        at = offline.client_time(request, job)
        try:
            if action == "complete":
                form = CompletionForm(request.POST, request.FILES)
                if form.is_valid():
                    services.complete_job(job, request.user, form.cleaned_data["note"], form.cleaned_data.get("photo"), at=at)
                    return offline.done(request, job, "Marked as completed. The customer is asked to confirm on their job card; "
                                                      "then the office confirms and arranges your payout.")
            elif action == "assess":
                assess = AssessmentForm(request.POST)
                lines = JobLineFormSet(request.POST, prefix="lines")
                if assess.is_valid() and lines.is_valid():
                    services.submit_assessment(job, request.user, assessment=assess.cleaned_data["assessment"],
                                               items=lines_from(lines), request=request)
                    return offline.done(request, job, "Price sent to the office for approval. Don't start work until it's paid.")
            elif action == "onmyway":
                services.on_my_way(job, request.user, request=request)
                return offline.done(request, job, "The customer can now see you're on the way. Keep this page open while you travel.")
            elif action == "arrive":
                services.check_in(job, request.user, request.POST.get("lat"), request.POST.get("lng"), request.POST.get("acc"),
                                  request=request, at=at)
                return offline.done(request, job, "Checked in. " + ("Location recorded." if job.arrival_method == "gps" else
                                    "Your phone didn't share a location, so the office will see a check-in without one."))
            elif action == "start":
                services.start_work(job, request.user, request=request, at=at)
                return offline.done(request, job, "Work started. Add progress updates as you go.")
            elif action == "update":
                upd_form = JobUpdateForm(request.POST, request.FILES)
                if upd_form.is_valid():
                    d = upd_form.cleaned_data
                    services.add_update(job, request.user, kind=d["kind"], text=d["text"], photo=d.get("photo"),
                                        visible=d["visible_to_customer"], at=at)
                    return offline.done(request, job, "Update added.")
            if offline.is_replay(request):   # a saved form that doesn't validate any more
                return offline.failed(request, "This saved action couldn't be accepted. Open the job and try again.")
        except ValidationError as e:
            if offline.is_replay(request):
                return offline.failed(request, " ".join(e.messages))
            messages.error(request, " ".join(e.messages))
    card_url = services.job_card_url(job)
    from apps.stock import services as stock
    from apps.stock.forms import IssueForm
    from . import chat
    from .dispatch import slot_text
    jr = getattr(job, "job_request", None)
    return render(request, "network/dash/field_job.html", {
        "chat_closed": not chat.is_open(job), "booking_slot": slot_text(jr) if jr else "",
        "mat": stock.job_materials_summary(job), "issue_form": IssueForm(initial={"store": stock.default_store_for(request.user)}), "can_issue": True,
        "next_url": request.path,
        "job": job, "form": form, "upd_form": upd_form, "assess": assess, "lines": lines,
        "pay_url": pay_link_url(job), "wa_pay": whatsapp_pay_message(job) if job.invoice else "",
        "updates": job.updates.select_related("author"), "card_url": card_url, "wa_card": whatsapp_card_message(job, card_url),
        "crumbs": [("My field work", reverse("netdash:field")), (job.reference, None)],
    })


@dashboard_required(Perm.FIELD_WORK)
@require_POST
def field_job_location(request, public_id):
    """Background ping from the technician's phone while on the way (JSON)."""
    pro = _my_pro(request)
    job = get_object_or_404(FieldJob, public_id=public_id)
    if pro is None or job.professional_id != pro.pk:
        raise PermissionDenied
    try:
        ok = services.live_update(job, request.POST.get("lat"), request.POST.get("lng"), request.POST.get("acc"))
    except ValidationError as e:
        return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=400)
    return JsonResponse({"ok": ok, "stop": not ok})


def whatsapp_card_message(job, card_url):
    text = (f"Hello {job.customer_name}, this is your Kelhonic job card for {job.reference}. Follow progress, approve the price "
            f"and confirm when the work is done here: {card_url}")
    digits = "".join(c for c in job.customer_phone if c.isdigit())
    if digits.startswith("0"):
        digits = ("254" if job.town.region.country.code == "KE" else "234") + digits[1:]
    return f"https://wa.me/{digits}?text={quote(text)}"


# ---------------------------------------------------------------------------
# Office: technicians
# ---------------------------------------------------------------------------
PRO_FILTERS = [
    Filter("profession", "Trade", "profession", Professional.Profession.choices, "All trades"),
    Filter("approved", "Verification", "is_approved", [("True", "Verified"), ("False", "Not verified")], "Any verification"),
    Filter("country", "Country", "employee__country__code", [("KE", "Kenya"), ("NG", "Nigeria")], "All countries"),
]


@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def pro_list(request):
    qs = Professional.objects.select_related("employee", "employee__country").prefetch_related("areas__town").annotate(
        pending_quals=Count("qualifications", filter=Q(qualifications__status="pending")))
    qs, page, ctx = build_list(request, qs, search_fields=["display_name", "call_phone", "employee__employee_number"],
                               filters=PRO_FILTERS, order=["display_name"])
    can_manage = has_perm(request.user, Perm.MANAGE_NETWORK)
    ctx.update({"page_title": "Technicians", "page_intro": "Kelhonic staff shown on Find a Technician. Only verified, consenting, active employees appear publicly.",
                "create_url": reverse("netdash:pro_new") if can_manage else "", "create_label": "Add technician",
                "search_placeholder": "Name, phone or employee number", "empty_icon": "person-badge",
                "empty_title": "No technicians listed yet", "empty_text": "Add an employee as a technician, set their service areas and verify them.",
                "crumbs": [("Technicians", None)]})
    return render(request, "network/dash/pro_list.html", ctx)


@dashboard_required(Perm.MANAGE_NETWORK)
def pro_form(request, public_id=None):
    pro = get_object_or_404(Professional, public_id=public_id) if public_id else None
    form = ProfessionalForm(request.POST or None, request.FILES or None, instance=pro)
    areas = ServiceAreaFormSet(request.POST or None, instance=pro or Professional(), prefix="areas")
    if request.method == "POST" and form.is_valid() and areas.is_valid():
        with transaction.atomic():
            obj = form.save(commit=False)
            if obj.is_approved and not obj.approved_at:
                obj.approved_by, obj.approved_at = request.user, timezone.now()
            if not obj.is_approved:
                obj.approved_by = obj.approved_at = None
            obj.save()
            areas.instance = obj
            areas.save()
            log_action(AuditLog.Action.UPDATED if pro else AuditLog.Action.CREATED, request=request, obj=obj,
                       details={"approved": obj.is_approved, "listed": obj.is_listed})
        if not obj.areas.exists():
            messages.warning(request, "Saved. Add at least one service area — technicians without one don't appear in searches.")
        else:
            messages.success(request, f"{obj.display_name} saved." + (" Now visible on Find a Technician." if obj.is_public else " Not public yet (check verification, consent and employment status)."))
        return redirect("netdash:pros")
    return render_form(request, form, title=f"Edit {pro.display_name}" if pro else "Add technician",
                       cancel_url=reverse("netdash:pros"), template="network/dash/pro_form.html",
                       fieldsets=[("Who", ["employee", "display_name", "profession", "photo", "headline", "bio", "years_experience", "skills"]),
                                  ("Contact shown to customers", ["call_phone", "whatsapp_phone"]),
                                  ("Verification and publishing", ["consent_given", "is_approved", "is_listed"]),
                                  ("Compensation (internal)", ["pay_type", "pay_rate", "mpesa_phone"])],
                       extra={"areas": areas, "obj": pro},
                       crumbs=[("Technicians", reverse("netdash:pros")), (pro.display_name if pro else "Add", None)])


# ---------------------------------------------------------------------------
# Office: field jobs
# ---------------------------------------------------------------------------
JOB_FILTERS = [Filter("status", "Status", "status", FieldJob.Status.choices, "All statuses")]


@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def job_list(request):
    qs = FieldJob.objects.select_related("professional", "town", "invoice", "invoice__currency")
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "customer_name", "customer_phone", "professional__display_name"],
                               filters=JOB_FILTERS, date_field="created_at", order=["-created_at"])
    ctx.update({"page_title": "Field jobs", "page_intro": "Jobs logged by technicians. Approve to issue the official invoice and payment link.",
                "search_placeholder": "Reference, customer or technician", "empty_icon": "tools",
                "empty_title": "No field jobs yet", "empty_text": "Jobs appear here when technicians log them from their phones.",
                "crumbs": [("Field jobs", None)]})
    return render(request, "network/dash/job_list.html", ctx)


@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def job_detail(request, public_id):
    job = get_object_or_404(FieldJob.objects.select_related("professional", "town__region__country", "invoice", "quotation", "client"),
                            public_id=public_id)
    can_manage = has_perm(request.user, Perm.MANAGE_NETWORK)
    approve = ApproveJobForm(initial={"tax_rate": job.town.region.country.default_tax_rate, "discount": 0})
    lines = JobLineFormSet(prefix="lines", initial=[{"description": i.description, "quantity": i.quantity, "unit": i.unit,
                                                     "unit_price": i.unit_price} for i in job.items.all()])
    if request.method == "POST" and can_manage:
        action = request.POST.get("action")
        try:
            if action == "approve":
                approve = ApproveJobForm(request.POST)
                lines = JobLineFormSet(request.POST, prefix="lines")
                if approve.is_valid() and lines.is_valid():
                    d = approve.cleaned_data
                    inv = services.approve_job(job, request.user, items=lines_from(lines), tax_rate=d["tax_rate"],
                                               discount=d.get("discount") or 0, allow_work_before_payment=d["allow_work_before_payment"],
                                               office_note=d["office_note"], request=request,
                                               warranty_months=d.get("warranty_months"))
                    messages.success(request, f"Approved. Invoice {inv.number} issued. Send the customer the payment link.")
                    return redirect("netdash:job", public_id=job.public_id)
            elif action == "reject":
                services.reject_job(job, request.user, request.POST.get("reason", "").strip() or "Not approved.", request=request)
                messages.success(request, "Job rejected and the technician told why.")
                return redirect("netdash:job", public_id=job.public_id)
            elif action == "confirm":
                payout = services.confirm_job(job, request.user, request=request)
                messages.success(request, "Completion confirmed." + (f" Payout {payout.reference} created." if payout else
                                                                     " No payout created: the invoice isn't fully paid yet."))
                return redirect("netdash:job", public_id=job.public_id)
            elif action == "schedule":
                from .forms import ScheduleForm
                sf = ScheduleForm(request.POST)
                if sf.is_valid():
                    when = sf.cleaned_data["scheduled_for"]
                    clash = services.schedule_conflicts(job.professional, when, exclude=job)
                    services.reschedule(job, request.user, when, request=request)
                    messages.success(request, "Visit time saved." + (f" Note: {job.professional.display_name} has another job "
                                                                    f"within two hours ({clash[0].reference})." if clash else ""))
                return redirect("netdash:job", public_id=job.public_id)
            elif action == "reassign":
                new = Professional.objects.filter(pk=request.POST.get("professional"), is_approved=True).first()
                if not new:
                    raise ValidationError("Choose a verified technician.")
                services.reassign(job, new, request.user, request=request)
                messages.success(request, f"Reassigned to {new.display_name}.")
                return redirect("netdash:job", public_id=job.public_id)
            elif action == "note":
                text = request.POST.get("text", "").strip()
                if text:
                    services.note_status(job, request.user, text, kind=JobUpdate.Kind.NOTE,
                                         visible=bool(request.POST.get("visible_to_customer")))
                    messages.success(request, "Note added.")
                return redirect("netdash:job", public_id=job.public_id)
            elif action == "resolve_dispute":
                job.disputed_at = None
                job.save(update_fields=["disputed_at", "updated_at"])
                services.note_status(job, request.user, "Office resolved the customer's concern. " + request.POST.get("text", "")[:500],
                                     kind=JobUpdate.Kind.NOTE)
                messages.success(request, "Marked as resolved.")
                return redirect("netdash:job", public_id=job.public_id)
            elif action == "cancel":
                if job.status in ("assigned", "logged", "approved") and not (job.invoice and job.invoice.amount_paid > 0):
                    job.status = FieldJob.Status.CANCELLED
                    job.save(update_fields=["status", "updated_at"])
                    if job.invoice:
                        from apps.invoices.services import cancel_invoice
                        cancel_invoice(job.invoice, request.user, request=request, reason=f"Field job {job.reference} cancelled")
                    messages.success(request, "Job cancelled.")
                else:
                    messages.error(request, "A job with payments can't be cancelled here. Handle it from the invoice.")
                return redirect("netdash:job", public_id=job.public_id)
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    from .forms import ScheduleForm
    approve.fields["warranty_months"].initial = job.warranty_months or WebsiteSetting.load().default_warranty_months
    trade_q = ["electrician", "both"] if job.service_type == "electrical" else ["plumber", "both"]
    from apps.stock import services as stock
    from apps.stock.forms import IssueForm
    from . import chat
    return render(request, "network/dash/job_detail.html", {
        "chat_closed": not (chat.is_open(job) and can_manage),
        "mat": stock.job_materials_summary(job), "issue_form": IssueForm(initial={"store": stock.default_store_for(job.professional.employee.user if job.professional.employee_id and job.professional.employee.user_id else request.user)}), "can_issue": has_perm(request.user, Perm.MANAGE_STOCK) or has_perm(request.user, Perm.MANAGE_NETWORK),
        "next_url": request.path,
        "updates": job.updates.select_related("author"), "card_url": services.job_card_url(job),
        "schedule_form": ScheduleForm(initial={"scheduled_for": timezone.localtime(job.scheduled_for) if job.scheduled_for else None}),
        "other_pros": Professional.objects.filter(is_approved=True, profession__in=trade_q).exclude(pk=job.professional_id).order_by("display_name"),
        "clash": services.schedule_conflicts(job.professional, job.scheduled_for, exclude=job),
        "claims": job.warranty_claims.all() if hasattr(job, "warranty_claims") else [],
        "job": job, "approve": approve, "lines": lines, "can_manage": can_manage, "pay_url": pay_link_url(job),
        "wa_pay": whatsapp_pay_message(job) if job.invoice else "", "payout": getattr(job, "payout", None),
        "review_url": services.review_url(job) if job.status == "confirmed" else "",
        "crumbs": [("Field jobs", reverse("netdash:jobs")), (job.reference, None)],
    })


# ---------------------------------------------------------------------------
# Office: payouts
# ---------------------------------------------------------------------------
PAYOUT_FILTERS = [Filter("status", "Status", "status", Payout.Status.choices, "All statuses")]


@dashboard_required(Perm.MANAGE_PAYOUTS, Perm.VIEW_NETWORK)
def payout_list(request):
    qs = Payout.objects.select_related("professional", "job", "job__invoice", "currency")
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "professional__display_name", "job__reference"],
                               filters=PAYOUT_FILTERS, order=["status", "-created_at"])
    from apps.finance import mpesa
    ctx.update({"page_title": "Technician payouts", "form": PayoutPaidForm(), "can_pay": has_perm(request.user, Perm.MANAGE_PAYOUTS),
                "mpesa_on": mpesa.enabled(),
                "page_intro": "Created automatically when the office confirms a completed job whose invoice is fully paid.",
                "empty_icon": "cash-stack", "empty_title": "No payouts yet", "empty_text": "Payouts appear after paid jobs are confirmed.",
                "crumbs": [("Payouts", None)]})
    return render(request, "network/dash/payout_list.html", ctx)


@require_POST
@dashboard_required(Perm.MANAGE_PAYOUTS)
def payout_pay(request, public_id):
    payout = get_object_or_404(Payout, public_id=public_id)
    form = PayoutPaidForm(request.POST)
    if form.is_valid():
        try:
            services.mark_payout_paid(payout, request.user, form.cleaned_data["method"], form.cleaned_data["reference"], request=request)
            messages.success(request, f"{payout.reference} marked as paid.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    else:
        messages.error(request, "Enter the payment method and transaction reference.")
    return redirect("netdash:payouts")


@require_POST
@dashboard_required(Perm.MANAGE_PAYOUTS)
def payout_mpesa(request, public_id):
    from apps.finance import mpesa
    payout = get_object_or_404(Payout, public_id=public_id)
    try:
        mpesa.pay(payout, request.user, request=request)
        messages.success(request, f"{payout.reference}: sent to M-Pesa. It's marked paid as soon as Safaricom confirms.")
    except ValidationError as e:
        messages.error(request, " ".join(e.messages))
    return redirect("netdash:payouts")


# ---------------------------------------------------------------------------
# Office: coverage (towns) and integrity
# ---------------------------------------------------------------------------
@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def coverage(request):
    from django.db.models import Count, Q
    country = request.GET.get("country", "KE").upper()
    regions = (Region.objects.filter(country__code=country)
               .annotate(n_towns=Count("towns", distinct=True),
                         n_pros=Count("towns__service_areas__professional", distinct=True,
                                      filter=Q(towns__service_areas__professional__is_approved=True)))
               .order_by("name"))
    return render(request, "network/dash/coverage.html", {
        "regions": regions, "country": country, "covered": sum(1 for r in regions if r.n_pros),
        "can_manage": has_perm(request.user, Perm.MANAGE_NETWORK), "crumbs": [("Coverage", None)],
    })


@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def region_towns(request, pk):
    from django.db.models import Count, Q
    region = get_object_or_404(Region.objects.select_related("country"), pk=pk)
    towns = region.towns.annotate(n_pros=Count("service_areas__professional", distinct=True,
                                                filter=Q(service_areas__professional__is_approved=True))).order_by("name")
    return render(request, "network/dash/region_towns.html", {
        "region": region, "towns": towns, "can_manage": has_perm(request.user, Perm.MANAGE_NETWORK),
        "crumbs": [("Coverage", f"{reverse('netdash:coverage')}?country={region.country.code}"), (region.name, None)],
    })


@dashboard_required(Perm.MANAGE_NETWORK)
def town_form(request, pk=None):
    town = get_object_or_404(Town, pk=pk) if pk else None
    initial = {} if town else {"region": request.GET.get("region")}
    form = TownForm(request.POST or None, instance=town, initial=initial)
    if request.method == "POST" and form.is_valid():
        t = form.save()
        messages.success(request, f"{t.name} saved. Technicians can now cover it.")
        return redirect("netdash:region", pk=t.region_id)
    return render_form(request, form, title=f"Edit {town.name}" if town else "Add a town or neighbourhood",
                       intro="Any town, estate or neighbourhood in Kenya or Nigeria. Click the map to set its centre point.",
                       cancel_url=reverse("netdash:region", args=[town.region_id]) if town else reverse("netdash:coverage"),
                       template="network/dash/town_form.html", extra={"obj": town},
                       crumbs=[("Coverage", reverse("netdash:coverage")), ("Town", None)])


@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def integrity(request):
    try:
        days = min(max(int(request.GET.get("days", 30)), 7), 365)
    except ValueError:
        days = 30
    if request.method == "POST" and has_perm(request.user, Perm.MANAGE_NETWORK):
        r = get_object_or_404(PaymentReport, pk=request.POST.get("report"))
        if request.POST.get("status") in dict(PaymentReport.Status.choices):
            r.status = request.POST["status"]
            r.office_notes = request.POST.get("notes", r.office_notes)
            r.save(update_fields=["status", "office_notes", "updated_at"])
            messages.success(request, f"{r.reference} updated.")
        return redirect("netdash:integrity")
    rows = services.integrity_report(days=days)
    return render(request, "network/dash/integrity.html", {
        "rows": rows, "flagged": sum(1 for r in rows if r["flag"]), "days": days,
        "reports": PaymentReport.objects.select_related("professional")[:30],
        "checks": ReceiptCheck.objects.select_related("payment")[:30],
        "failed_checks": ReceiptCheck.objects.filter(genuine=False, created_at__gte=timezone.now() - timedelta(days=days)).count(),
        "crumbs": [("Integrity", None)],
    })


# ---------------------------------------------------------------------------
# Field app: "Request a technician now" offers (see dispatch.py)
# ---------------------------------------------------------------------------
def _offer_json(o):
    from .dispatch import slot_text
    req = o.request
    extra = []
    if req.price_guide_id:
        extra.append(f"Customer saw: {req.price_guide.task}, {req.price_guide.price_range}")
    if req.surcharge_percent:
        extra.append(f"{req.surcharge_label} applies")
    if req.preferred_professional_id == o.professional_id:
        extra.append("This customer asked for you again")
    return {"id": o.pk, "service": req.get_service_type_display(), "service_type": req.service_type,
            "km": float(o.distance_km), "from_phone": o.distance_from_live, "town": req.town.name,
            "problem": req.description[:300], "seconds_left": o.seconds_left, "round": o.round,
            "booking": slot_text(req), "extra": " · ".join(extra),
            "total": settings.REQUEST_NOW["booking_offer_minutes"] * 60 if req.is_booking else settings.REQUEST_NOW["offer_seconds"],
            "accept": reverse("netdash:offer_accept", args=[o.pk]), "decline": reverse("netdash:offer_decline", args=[o.pk])}


@dashboard_required(Perm.FIELD_WORK)
def field_offers(request):
    """Polled by the field app every few seconds. POST also reports the phone's position while Available."""
    from . import dispatch
    pro = _my_pro(request)
    if pro is None:
        raise PermissionDenied
    located = False
    if request.method == "POST" and request.POST.get("lat"):
        try:
            located = dispatch.update_position(pro, request.POST.get("lat"), request.POST.get("lng"))
        except ValidationError:
            located = False
    offers = dispatch.offers_for(pro)
    return JsonResponse({"status": pro.live_status, "located": located, "offers": [_offer_json(o) for o in offers]})


@require_POST
@dashboard_required(Perm.FIELD_WORK)
def offer_accept(request, pk):
    from . import dispatch
    from .models import JobOffer
    pro = _my_pro(request)
    offer = get_object_or_404(JobOffer, pk=pk)
    if pro is None or offer.professional_id != pro.pk:
        raise PermissionDenied
    try:
        job = dispatch.accept(offer, pro, request=request)
    except ValidationError as e:
        if request.headers.get("Accept", "").startswith("application/json"):
            return JsonResponse({"ok": False, "error": " ".join(e.messages)}, status=409)
        messages.error(request, " ".join(e.messages))
        return redirect("netdash:field")
    url = reverse("netdash:field_job", args=[job.public_id])
    if request.headers.get("Accept", "").startswith("application/json"):
        return JsonResponse({"ok": True, "url": url})
    messages.success(request, f"Job {job.reference} is yours. Call {job.customer_name} and head over: your location is shared until you check in.")
    return redirect(url)


@require_POST
@dashboard_required(Perm.FIELD_WORK)
def offer_decline(request, pk):
    from . import dispatch
    from .models import JobOffer
    pro = _my_pro(request)
    offer = get_object_or_404(JobOffer, pk=pk)
    if pro is None or offer.professional_id != pro.pk:
        raise PermissionDenied
    dispatch.decline(offer, pro)
    if request.headers.get("Accept", "").startswith("application/json"):
        return JsonResponse({"ok": True})
    return redirect("netdash:field")


# ---------------------------------------------------------------------------
# Office: customer requests ("Request a technician now")
# ---------------------------------------------------------------------------
REQUEST_FILTERS = [
    Filter("status", "Status", "status", [("searching", "Finding a technician"), ("accepted", "Accepted"),
                                         ("none", "No technician — call the customer"), ("cancelled", "Cancelled")], "All statuses"),
    Filter("service", "Service", "service_type", [("electrical", "Electrical"), ("plumbing", "Plumbing")], "All services"),
]


@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def request_list(request):
    from . import dispatch
    from .models import JobRequest
    dispatch.advance_all()   # move along any request nobody is watching
    qs = JobRequest.objects.select_related("town", "accepted_by", "field_job").annotate(n_offers=Count("offers"))
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "customer_name", "customer_phone", "town__name"],
                               filters=REQUEST_FILTERS, date_field="created_at", order=["-created_at"])
    ctx.update({"page_title": "Customer requests",
                "page_intro": "Requests from 'Request a technician now'. The nearest available technicians are asked automatically; "
                              "red rows had no taker and need a call from the office.",
                "search_placeholder": "Reference, customer, phone or town", "empty_icon": "broadcast",
                "empty_title": "No requests yet", "empty_text": "Customer requests appear here as soon as they're sent.",
                "crumbs": [("Customer requests", None)]})
    return render(request, "network/dash/request_list.html", ctx)


@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def request_detail(request, public_id):
    from urllib.parse import urlencode
    from . import dispatch
    from .models import JobRequest
    req = get_object_or_404(JobRequest.objects.select_related("town__region__country", "accepted_by", "field_job", "office_handled_by"),
                            public_id=public_id)
    req = dispatch.advance(req)
    can_manage = has_perm(request.user, Perm.MANAGE_NETWORK)
    if request.method == "POST" and can_manage:
        action = request.POST.get("action")
        if action == "handled" and not req.office_handled_at:
            req.office_handled_by, req.office_handled_at = request.user, timezone.now()
            req.save(update_fields=["office_handled_by", "office_handled_at", "updated_at"])
            log_action(AuditLog.Action.STATUS_CHANGED, request=request, obj=req, details={"to": "office_handled"})
            messages.success(request, "Marked as handled.")
        elif action == "cancel":
            try:
                dispatch.cancel(req, reason=f"Cancelled by the office ({request.user.get_full_name() or request.user.username})")
                messages.success(request, "Request cancelled.")
            except ValidationError as e:
                messages.error(request, " ".join(e.messages))
        return redirect("netdash:request", public_id=req.public_id)
    dispatch_url = reverse("netdash:dispatch") + "?" + urlencode({
        "customer_name": req.customer_name, "customer_phone": req.customer_phone, "customer_email": req.customer_email,
        "description": req.description, "location_detail": req.location_detail, "service_type": req.service_type})
    return render(request, "network/dash/request_detail.html", {
        "slot": __import__("apps.network.dispatch", fromlist=["slot_text"]).slot_text(req),
        "req": req, "offers": req.offers.select_related("professional").order_by("round", "distance_km"),
        "can_manage": can_manage, "dispatch_url": dispatch_url,
        "crumbs": [("Customer requests", reverse("netdash:requests")), (req.reference, None)]})
