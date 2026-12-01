"""
Job management and verification screens:
- office: dispatch a job, weekly schedule, technician verification (qualifications)
- technician: own profile and qualifications
- customer: the digital job card (approve price, follow progress, sign off, report a problem)
"""
from datetime import datetime, timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.http import Http404
from django.http import JsonResponse
from django.views.decorators.cache import never_cache
from django.shortcuts import get_object_or_404, redirect, render
from django.conf import settings
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import get_language, gettext as _

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.files import serve_private_file
from apps.core.utils import is_rate_limited

from . import services
from .forms import (CardApproveForm, CardProblemForm, CardSignoffForm, DispatchForm, MyProfileForm, QualificationForm)
from .models import FieldJob, JobUpdate, Professional, Qualification, Town


def _my_pro(request):
    return Professional.objects.filter(employee__user=request.user).select_related("employee").first()


# ---------------------------------------------------------------------------
# Office: dispatch
# ---------------------------------------------------------------------------
@dashboard_required(Perm.MANAGE_NETWORK)
def dispatch(request):
    initial = {}
    for key in ("customer_name", "customer_phone", "customer_email", "description", "location_detail"):
        if request.GET.get(key):
            initial[key] = request.GET[key][:500]
    if request.GET.get("professional"):
        initial["professional"] = request.GET["professional"]
    if request.GET.get("service_type") in ("electrical", "plumbing"):
        initial["service_type"] = request.GET["service_type"]
    repeat = None
    if request.GET.get("repeat"):
        repeat = FieldJob.objects.filter(public_id=request.GET["repeat"]).select_related("professional", "town").first()
        if repeat:
            initial.update(customer_name=repeat.customer_name, customer_phone=repeat.customer_phone,
                           customer_email=repeat.customer_email, town=repeat.town_id, location_detail=repeat.location_detail,
                           service_type=repeat.service_type, professional=repeat.professional_id,
                           description=f"Repeat booking (previous job {repeat.reference}). ")
    callback = None
    if request.GET.get("callback"):
        from apps.callcenter.models import CallbackRequest
        callback = CallbackRequest.objects.filter(public_id=request.GET["callback"]).first()
        if callback:
            initial.update(customer_name=callback.full_name, customer_phone=callback.phone, customer_email=callback.email,
                           location_detail=callback.location, description=callback.message)
    form = DispatchForm(request.POST or None, initial=initial)
    suggestions, conflicts = [], []
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        pro, when = d["professional"], d.get("scheduled_for")
        conflicts = services.schedule_conflicts(pro, when)
        if "suggest" in request.POST:
            suggestions = services.suggest_technicians(trade=d["service_type"], town=d["town"], when=when)
        elif conflicts and not request.POST.get("ignore_conflicts"):
            messages.warning(request, f"{pro.display_name} already has {len(conflicts)} job(s) within two hours of that time. "
                                      "Choose another time or technician, or tick 'Assign anyway'.")
        else:
            try:
                job = services.dispatch_job(
                    professional=pro, user=request.user, customer_name=d["customer_name"], customer_phone=d["customer_phone"],
                    customer_email=d.get("customer_email", ""), town=d["town"], location_detail=d["location_detail"],
                    description=d["description"], service_type=d["service_type"], scheduled_for=when,
                    office_note=d.get("office_note", ""), source="booking" if (repeat or callback) else "office",
                    repeat_of=repeat, request=request)
                if callback and callback.is_open:
                    from apps.callcenter import services as cc
                    cc.complete(callback, request.user, "technician", f"Job {job.reference} assigned to {pro.display_name}.", request=request)
                messages.success(request, f"Job {job.reference} assigned to {pro.display_name}. They've been notified.")
                return redirect("netdash:job", public_id=job.public_id)
            except ValidationError as e:
                messages.error(request, " ".join(e.messages))
    elif request.method == "POST" and "suggest" in request.POST:
        # suggestions only need trade + town
        town = Town.objects.filter(pk=request.POST.get("town") or 0).select_related("region__country").first()
        if town and request.POST.get("service_type") in ("electrical", "plumbing"):
            suggestions = services.suggest_technicians(trade=request.POST["service_type"], town=town)
            form.errors.pop("professional", None)
    return render(request, "network/dash/dispatch.html", {
        "form": form, "suggestions": suggestions, "conflicts": conflicts, "repeat": repeat, "callback": callback,
        "crumbs": [("Field jobs", reverse("netdash:jobs")), ("Assign a job", None)],
    })


# ---------------------------------------------------------------------------
# Office: weekly schedule
# ---------------------------------------------------------------------------
@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def schedule(request):
    try:
        start = datetime.strptime(request.GET.get("week", ""), "%Y-%m-%d").date()
    except ValueError:
        start = timezone.localdate()
    start -= timedelta(days=start.weekday())
    days = [start + timedelta(days=i) for i in range(7)]
    tz = timezone.get_current_timezone()
    t0 = timezone.make_aware(datetime.combine(start, datetime.min.time()), tz)
    t1 = t0 + timedelta(days=7)
    trade = request.GET.get("trade", "")
    pros = Professional.objects.filter(is_approved=True).select_related("employee").order_by("display_name")
    if trade in ("electrician", "plumber"):
        pros = pros.filter(profession__in=[trade, "both"])
    jobs = list(FieldJob.objects.filter(scheduled_for__gte=t0, scheduled_for__lt=t1).exclude(
        status__in=["rejected", "cancelled"]).select_related("town", "professional").order_by("scheduled_for"))
    grid = []
    for p in pros:
        row = {"pro": p, "status": p.live_status, "cells": [], "count": 0}
        for d in days:
            cell = [j for j in jobs if j.professional_id == p.pk and timezone.localtime(j.scheduled_for).date() == d]
            # flag clashes within two hours
            for a in cell:
                a.clash = any(b is not a and abs((a.scheduled_for - b.scheduled_for).total_seconds()) < 7200 for b in cell)
            row["cells"].append(cell)
            row["count"] += len(cell)
        grid.append(row)
    unscheduled = FieldJob.objects.filter(scheduled_for__isnull=True, status__in=["assigned", "logged", "approved", "paid", "in_progress"]) \
        .select_related("professional", "town").order_by("created_at")[:50]
    return render(request, "network/dash/schedule.html", {
        "days": days, "grid": grid, "unscheduled": unscheduled, "trade": trade, "today": timezone.localdate(),
        "prev": (start - timedelta(days=7)).isoformat(), "next": (start + timedelta(days=7)).isoformat(),
        "this_week": (timezone.localdate() - timedelta(days=timezone.localdate().weekday())).isoformat(),
        "can_manage": has_perm(request.user, Perm.MANAGE_NETWORK), "crumbs": [("Schedule", None)],
    })


# ---------------------------------------------------------------------------
# Office: verification
# ---------------------------------------------------------------------------
@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def verification(request, public_id):
    pro = get_object_or_404(Professional.objects.select_related("employee"), public_id=public_id)
    can_manage = has_perm(request.user, Perm.MANAGE_NETWORK)
    form = QualificationForm()
    if request.method == "POST":
        if not can_manage:
            raise PermissionDenied
        action = request.POST.get("action")
        if action == "add":
            form = QualificationForm(request.POST, request.FILES)
            if form.is_valid():
                q = form.save(commit=False)
                q.professional = pro
                if request.POST.get("verify_now"):
                    q.status, q.verified_by, q.verified_at = Qualification.Status.VERIFIED, request.user, timezone.now()
                q.save()
                log_action(AuditLog.Action.CREATED, request=request, obj=q, details={"status": q.status})
                messages.success(request, "Qualification added.")
                return redirect("netdash:verification", public_id=pro.public_id)
        elif action in ("verify", "reject", "reset"):
            q = get_object_or_404(pro.qualifications, pk=request.POST.get("qualification"))
            if action == "verify":
                if q.is_expired:
                    messages.error(request, "This has expired. Ask for the renewed document first.")
                    return redirect("netdash:verification", public_id=pro.public_id)
                q.status, q.verified_by, q.verified_at, q.note = Qualification.Status.VERIFIED, request.user, timezone.now(), \
                    request.POST.get("note", "")[:250] or q.note
            elif action == "reject":
                q.status, q.verified_by, q.verified_at = Qualification.Status.REJECTED, request.user, timezone.now()
                q.note = request.POST.get("note", "")[:250] or "Not accepted."
            else:
                q.status, q.verified_by, q.verified_at = Qualification.Status.PENDING, None, None
            q.save()
            log_action(AuditLog.Action.APPROVED if action == "verify" else AuditLog.Action.STATUS_CHANGED, request=request, obj=q,
                       details={"status": q.status, "note": q.note})
            user = pro.employee.user
            if user and action != "reset":
                from apps.notifications.models import Notification
                from apps.notifications.services import notify_users
                notify_users([user], category=Notification.Category.SYSTEM,
                             title=f"{q.title}: {'verified' if action == 'verify' else 'not accepted'}"[:200],
                             message=q.note, link=reverse("netdash:field_profile"))
            messages.success(request, f"{q.title}: {q.get_status_display().lower()}.")
            return redirect("netdash:verification", public_id=pro.public_id)
    quals = pro.qualifications.select_related("verified_by")
    checks = {
        "employee": pro.employee.employment_status in ("active", "probation") and not pro.employee.is_archived,
        "consent": pro.consent_given, "photo": bool(pro.public_photo), "areas": pro.areas.exists(),
        "id_check": any(q.kind == "id_check" and q.status == "verified" for q in quals),
        "trade": any(q.kind in ("licence", "certificate") and q.status == "verified" and not q.is_expired for q in quals),
        "skills": pro.skills.exists(),
    }
    return render(request, "network/dash/verification.html", {
        "pro": pro, "quals": quals, "form": form, "can_manage": can_manage, "checks": checks,
        "ready": all(checks.values()),
        "crumbs": [("Technicians", reverse("netdash:pros")), (pro.display_name, reverse("netdash:pro_edit", args=[pro.public_id]) if can_manage else None),
                   ("Verification", None)],
    })


@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK, Perm.FIELD_WORK)
def qualification_document(request, pk):
    q = get_object_or_404(Qualification.objects.select_related("professional__employee"), pk=pk)
    mine = q.professional.employee.user_id == request.user.pk
    if not (mine or has_perm(request.user, Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)):
        raise PermissionDenied
    if not q.document:
        raise Http404
    return serve_private_file(request, q.document, f"{q.title}", obj=q)


# ---------------------------------------------------------------------------
# Technician: own profile
# ---------------------------------------------------------------------------
@dashboard_required(Perm.FIELD_WORK)
def field_profile(request):
    pro = _my_pro(request)
    if pro is None:
        return render(request, "network/dash/field_none.html", {"crumbs": [("My profile", None)]})
    form = MyProfileForm(instance=pro)
    qform = QualificationForm()
    qform.fields.pop("show_publicly")
    if request.method == "POST":
        if request.POST.get("action") == "profile":
            form = MyProfileForm(request.POST, instance=pro)
            if form.is_valid():
                form.save()
                log_action(AuditLog.Action.UPDATED, request=request, obj=pro, details={"self_service": True})
                messages.success(request, "Profile saved.")
                return redirect("netdash:field_profile")
        elif request.POST.get("action") == "qualification":
            qform = QualificationForm(request.POST, request.FILES)
            qform.fields.pop("show_publicly")
            if qform.is_valid():
                if not qform.cleaned_data.get("document"):
                    qform.add_error("document", "Attach a photo or PDF of the document so the office can check it.")
                else:
                    q = qform.save(commit=False)
                    q.professional, q.status = pro, Qualification.Status.PENDING
                    q.save()
                    log_action(AuditLog.Action.CREATED, request=request, obj=q, details={"self_service": True})
                    from apps.accounts.models import Role
                    from apps.notifications.models import Notification
                    from apps.notifications.services import notify_roles
                    notify_roles([Role.OPERATIONS_MANAGER], category=Notification.Category.SYSTEM,
                                 title=f"Qualification to verify: {pro.display_name}"[:200], message=q.title,
                                 link=reverse("netdash:verification", args=[pro.public_id]))
                    messages.success(request, "Sent to the office to verify.")
                    return redirect("netdash:field_profile")
    return render(request, "network/dash/field_profile.html", {
        "pro": pro, "form": form, "qform": qform, "quals": pro.qualifications.all(),
        "crumbs": [("My field work", reverse("netdash:field")), ("My profile", None)],
    })


# ---------------------------------------------------------------------------
# Customer: digital job card
# ---------------------------------------------------------------------------
@never_cache
def job_card_live(request, token):
    """Polled by the customer's job card while the technician is on the way."""
    job = services.job_from_card_token(token)
    if job is None:
        raise Http404
    return JsonResponse(services.live_view(job))


def job_card(request, token):
    job = services.job_from_card_token(token)
    if job is None:
        raise Http404
    approve_form, signoff_form, problem_form = CardApproveForm(), CardSignoffForm(), CardProblemForm()
    if request.method == "POST":
        if is_rate_limited(request, "jobcard"):
            messages.error(request, _("Too many requests. Please try again later."))
            return redirect(request.path)
        action = request.POST.get("action")
        try:
            if action == "approve":
                approve_form = CardApproveForm(request.POST)
                if approve_form.is_valid():
                    services.customer_approve(job, approve_form.cleaned_data["name"])
                    messages.success(request, _("Thank you. You've accepted the price."))
                    return redirect(request.path)
            elif action == "signoff":
                signoff_form = CardSignoffForm(request.POST)
                if signoff_form.is_valid():
                    services.customer_signoff(job, signoff_form.cleaned_data["name"], signoff_form.cleaned_data.get("note", ""))
                    messages.success(request, _("Thank you for confirming. We hope you're happy with the work."))
                    return redirect(request.path)
            elif action == "problem":
                problem_form = CardProblemForm(request.POST)
                if problem_form.is_valid():
                    d = problem_form.cleaned_data
                    if job.status == FieldJob.Status.CONFIRMED:
                        from apps.care.services import open_warranty_claim
                        claim = open_warranty_claim(job=job, name=d["name"], phone=job.customer_phone, description=d["problem"])
                        messages.success(request, _("We've received your warranty claim %(ref)s. Our team will contact you.") % {"ref": claim.reference})
                    else:
                        services.customer_dispute(job, d["name"], d["problem"])
                        messages.success(request, _("Thank you. Our office has been told and will contact you."))
                    return redirect(request.path)
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
    from apps.core.models import WebsiteSetting
    updates = job.updates.filter(visible_to_customer=True).select_related("author")
    pay_url = ""
    if job.invoice and job.invoice.status not in ("paid", "cancelled", "draft"):
        from apps.invoices.services import pay_link
        pay_url = pay_link(job.invoice)
    steps = _card_steps(job)
    from apps.notifications.services import push_enabled
    job_request = getattr(job, "job_request", None)
    alerts_url = reverse("network:request_push", args=[job_request.token]) \
        if job_request and push_enabled() and not job.arrived_at and job.is_open else ""
    return render(request, "network/job_card.html", {
        "alerts_url": alerts_url, "push_key": settings.VAPID_PUBLIC_KEY if alerts_url else "",
        "job": job, "token": token, "updates": updates, "pay_url": pay_url, "steps": steps, "pro": job.professional,
        "approve_form": approve_form, "signoff_form": signoff_form, "problem_form": problem_form,
        "site": WebsiteSetting.load(), "review_url": services.review_url(job) if job.status == "confirmed" and not hasattr(job, "review") else "",
        "google_url": __import__("apps.network.reviews", fromlist=["google_link"]).google_link(job, "jobcard"),
        "rebook_url": (reverse("network:request") + f"?rebook={job.professional.public_id}") if job.professional.is_public
                      else reverse("network:request") + f"?service={job.service_type}",
        "job_request": job_request,
        "booking_slot": __import__("apps.network.dispatch", fromlist=["slot_text"]).slot_text(job_request) if job_request else "",
        "chat_url": reverse("network:job_card_chat", args=[token]),
        "chat_shown": job.status not in ("rejected", "cancelled") or job.messages.exists(),
        "chat_readonly": not __import__("apps.network.chat", fromlist=["is_open"]).is_open(job),
    })


def _card_steps(job):
    S = FieldJob.Status
    order = [S.ASSIGNED, S.LOGGED, S.APPROVED, S.PAID, S.IN_PROGRESS, S.COMPLETED, S.CONFIRMED]
    labels = [(_("Booked"), S.ASSIGNED), (_("Price approved"), S.APPROVED), (_("Paid"), S.PAID),
              (_("Work in progress"), S.IN_PROGRESS), (_("Done"), S.COMPLETED), (_("Confirmed"), S.CONFIRMED)]
    pos = order.index(job.status) if job.status in order else -1
    out = []
    for label, st in labels:
        i = order.index(st)
        state = "done" if pos > i or (pos == i and st == S.CONFIRMED) else "now" if pos == i else "todo"
        if st == S.PAID and job.paid_at:
            state = "done"
        out.append({"label": label, "state": state})
    return out
