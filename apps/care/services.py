"""Rules for warranty claims and maintenance plans."""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action

from .models import MaintenancePlan, PlanSubscription, WarrantyClaim, add_months

CARE_ROLES = ["operations_manager", "sales"]


def _notify(title, message, link):
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    transaction.on_commit(lambda: notify_roles(CARE_ROLES, category=Notification.Category.SYSTEM, title=title[:200],
                                               message=message, link=link))


# ---------------------------------------------------------------------------
# Warranty
# ---------------------------------------------------------------------------
def open_warranty_claim(*, job, name, phone, description, user=None):
    if not description.strip():
        raise ValidationError("Please describe the problem.")
    open_claim = job.warranty_claims.filter(status__in=WarrantyClaim.OPEN).first()
    if open_claim:
        open_claim.description += f"\n\n[{timezone.localtime():%d %b %H:%M}] {description.strip()[:1500]}"
        open_claim.save(update_fields=["description", "updated_at"])
        return open_claim
    claim = WarrantyClaim.objects.create(job=job, customer_name=name[:150], phone=(phone or job.customer_phone)[:30],
                                         description=description.strip()[:3000], within_warranty=job.under_warranty)
    from apps.network.services import note_status
    from apps.network.models import JobUpdate
    note_status(job, user, f"Warranty claim {claim.reference} opened: {description[:300]}", kind=JobUpdate.Kind.ISSUE,
                author_label="" if user else name)
    _notify(f"Warranty claim: {job.reference}" + ("" if claim.within_warranty else " (outside warranty)"),
            f"{name}: {description[:150]}", f"/dashboard/care/claims/{claim.public_id}/")
    log_action(AuditLog.Action.CREATED, user=user, obj=claim, details={"job": job.reference, "within_warranty": claim.within_warranty})
    return claim


@transaction.atomic
def approve_claim(claim, user, *, professional=None, scheduled_for=None, note="", request=None):
    """Accept a claim and book a free repair visit (no charge to the customer)."""
    from apps.network import services as net
    from apps.network.models import FieldJob
    if claim.status not in (WarrantyClaim.Status.NEW, WarrantyClaim.Status.REVIEWING):
        raise ValidationError("This claim has already been decided.")
    job = claim.job
    pro = professional or job.professional
    repair = net.dispatch_job(
        professional=pro, user=user, customer_name=job.customer_name, customer_phone=job.customer_phone,
        customer_email=job.customer_email, town=job.town, location_detail=job.location_detail,
        description=f"Warranty repair for {job.reference} (claim {claim.reference}): {claim.description[:800]}",
        service_type=job.service_type, scheduled_for=scheduled_for, office_note=note or "Warranty repair: no charge to the customer.",
        source="office", repeat_of=job, request=request)
    # covered work: no price, no payment, technician can start straight away
    repair.status, repair.allow_work_before_payment = FieldJob.Status.PAID, True
    repair.save(update_fields=["status", "allow_work_before_payment", "updated_at"])
    claim.status, claim.repair_job, claim.handled_by = WarrantyClaim.Status.APPROVED, repair, user
    claim.office_notes = (claim.office_notes + "\n" + note).strip()
    claim.save()
    log_action(AuditLog.Action.APPROVED, request=request, user=user, obj=claim, details={"repair_job": repair.reference})
    return repair


def reject_claim(claim, user, reason, request=None):
    if claim.status not in WarrantyClaim.OPEN:
        raise ValidationError("This claim is already closed.")
    if not reason.strip():
        raise ValidationError("Give the reason, it's shown to the customer.")
    claim.status, claim.resolution, claim.handled_by, claim.resolved_at = WarrantyClaim.Status.REJECTED, reason, user, timezone.now()
    claim.save()
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=claim, details={"to": "rejected"})


def resolve_claim(claim, user, resolution, request=None):
    claim.status, claim.resolution, claim.handled_by, claim.resolved_at = WarrantyClaim.Status.RESOLVED, resolution, user, timezone.now()
    claim.save()
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=claim, details={"to": "resolved"})


# ---------------------------------------------------------------------------
# Maintenance plans
# ---------------------------------------------------------------------------
def request_plan(*, plan, data, language="en", ip=None):
    sub = PlanSubscription.objects.create(plan=plan, language=language, consent_given=True, **data)
    _notify(f"Maintenance plan request: {plan.name}", f"{sub.customer_name} · {sub.phone} · {sub.town.name}",
            f"/dashboard/care/plans/subscriptions/{sub.public_id}/")
    if sub.email:
        from apps.core.utils import send_templated_email
        transaction.on_commit(lambda: send_templated_email(
            f"Maintenance plan request received — {sub.reference}", "emails/plan_requested.html", {"sub": sub}, [sub.email]))
    return sub


def _client_for(sub, user):
    from apps.clients.models import Client
    digits = "".join(c for c in sub.phone if c.isdigit())[-9:]
    c = None
    if sub.email:
        c = Client.objects.filter(is_archived=False, email__iexact=sub.email).first()
    if not c and digits:
        c = next((x for x in Client.objects.filter(is_archived=False, phone__contains=digits[-7:])
                  if "".join(ch for ch in x.phone if ch.isdigit()).endswith(digits)), None)
    return c or Client.objects.create(
        name=sub.customer_name, email=sub.email, phone=sub.phone, country=sub.plan.country, county_state=sub.town.region.name,
        city=sub.town.name, physical_address=sub.location_detail, notes=f"Maintenance plan {sub.reference}.", created_by=user)


@transaction.atomic
def activate(sub, user, *, start_date, professional=None, bill=True, request=None):
    """Start a plan: set the visit schedule and (optionally) issue the yearly invoice."""
    from apps.invoices.models import Invoice, InvoiceItem
    from apps.invoices.services import issue_invoice, recalculate
    if sub.status not in (PlanSubscription.Status.REQUESTED, PlanSubscription.Status.PAUSED):
        raise ValidationError("Only requested or paused plans can be activated.")
    plan = sub.plan
    sub.status, sub.start_date, sub.next_visit_on = PlanSubscription.Status.ACTIVE, start_date, start_date
    if professional:
        sub.preferred_professional = professional
    sub.activated_by = user
    if bill and not sub.invoice and plan.price_per_year > 0:
        client = _client_for(sub, user)
        inv = Invoice.objects.create(client=client, country=plan.country, currency=plan.country.currency,
                                     issue_date=timezone.localdate(), due_date=timezone.localdate() + timedelta(days=7),
                                     tax_rate=plan.country.default_tax_rate, created_by=user,
                                     notes=f"Maintenance plan {sub.reference}: {plan.visits_per_year} visits a year from {start_date:%d %b %Y}.")
        InvoiceItem.objects.create(invoice=inv, description=f"{plan.name} — 12 months ({plan.visits_per_year} visits)",
                                   quantity=Decimal("1"), unit="year", unit_price=plan.price_per_year, order=0)
        recalculate(inv)
        issue_invoice(inv, user, request=request, send_email=bool(client.email))
        sub.invoice = inv
    sub.save()
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=sub,
               details={"to": "active", "start": start_date.isoformat(), "invoice": sub.invoice.number if sub.invoice else None})
    return sub


def set_status(sub, user, status, request=None):
    if status not in (PlanSubscription.Status.PAUSED, PlanSubscription.Status.CANCELLED, PlanSubscription.Status.ACTIVE):
        raise ValidationError("Unknown status.")
    sub.status = status
    sub.save(update_fields=["status", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=sub, details={"to": status})


def book_visit(sub, user=None, request=None):
    """Create the next plan visit as a field job. Covered by the plan, so it's ready to start once the plan is paid."""
    from apps.network import services as net
    from apps.network.models import FieldJob
    if sub.status != PlanSubscription.Status.ACTIVE:
        raise ValidationError("The plan isn't active.")
    if sub.current_job and sub.current_job.is_open:
        raise ValidationError(f"Visit {sub.current_job.reference} is already booked.")
    if sub.invoice and sub.invoice.status != "paid":
        raise ValidationError(f"The plan invoice {sub.invoice.number} isn't paid yet.")
    pro = sub.preferred_professional
    if not pro or not pro.is_approved:
        raise ValidationError("Choose a verified technician for this plan first.")
    plan = sub.plan
    trade = "plumbing" if plan.trade == "plumbing" else "electrical"
    when = timezone.make_aware(datetime.combine(max(sub.next_visit_on or timezone.localdate(), timezone.localdate()), time(9, 0)))
    job = net.dispatch_job(
        professional=pro, user=user, customer_name=sub.customer_name, customer_phone=sub.phone, customer_email=sub.email,
        town=sub.town, location_detail=sub.location_detail, service_type=trade, scheduled_for=when, source="plan",
        description=f"Maintenance plan visit {sub.visits_done + 1} ({plan.name}, {sub.reference}). Checklist:\n- " +
                    "\n- ".join(plan.includes_list()) + (f"\nProperty: {sub.property_note}" if sub.property_note else ""),
        office_note="Plan visit: already paid under the plan. Don't charge the customer; record any extra work as a new job.",
        request=request)
    job.status, job.invoice, job.paid_at = FieldJob.Status.PAID, sub.invoice, timezone.now() if sub.invoice else None
    job.allow_work_before_payment = sub.invoice is None
    job.client = sub.invoice.client if sub.invoice else None
    job.save(update_fields=["status", "invoice", "paid_at", "allow_work_before_payment", "client", "updated_at"])
    sub.current_job = job
    sub.save(update_fields=["current_job", "updated_at"])
    return job


def daily_plan_visits():
    """Advance finished visits and book the ones due within a week. Returns (booked, advanced, needs_attention)."""
    booked = advanced = attention = 0
    today = timezone.localdate()
    for sub in PlanSubscription.objects.filter(status=PlanSubscription.Status.ACTIVE).select_related(
            "plan", "current_job", "preferred_professional", "invoice"):
        job = sub.current_job
        if job and job.status in ("completed", "confirmed"):
            sub.visits_done += 1
            sub.next_visit_on = add_months(sub.next_visit_on or today, sub.plan.interval_months)
            sub.current_job = None
            sub.save(update_fields=["visits_done", "next_visit_on", "current_job", "updated_at"])
            advanced += 1
        elif job and job.status in ("rejected", "cancelled"):
            sub.current_job = None
            sub.save(update_fields=["current_job", "updated_at"])
        if sub.current_job is None and sub.next_visit_on and sub.next_visit_on <= today + timedelta(days=7):
            try:
                book_visit(sub)
                booked += 1
            except ValidationError as e:
                attention += 1
                from django.core.cache import cache
                if cache.add(f"plan-attention:{sub.pk}:{today}", 1, 86400):
                    _notify(f"Plan visit due: {sub.reference}", " ".join(e.messages), f"/dashboard/care/plans/subscriptions/{sub.public_id}/")
    return booked, advanced, attention


# ---------------------------------------------------------------------------
# Public tracking: one box for any reference
# ---------------------------------------------------------------------------
def _digits(s):
    return "".join(c for c in (s or "") if c.isdigit())


def track(reference, phone):
    """Find a request by reference and confirm it with the phone number used. Returns a dict or None."""
    from apps.callcenter.models import CallbackRequest
    from apps.enquiries.models import Enquiry
    from apps.network.models import FieldJob, PaymentReport
    from apps.network.services import job_card_url
    ref = (reference or "").strip().upper()
    tail = _digits(phone)[-7:]
    if len(ref) < 6 or len(tail) < 7:
        return None

    def ok(p):
        return _digits(p).endswith(tail)

    j = FieldJob.objects.filter(reference__iexact=ref).select_related("professional").first()
    if j and ok(j.customer_phone):
        return {"kind": "job", "reference": j.reference, "status": j.get_status_display(), "updated": j.updated_at,
                "detail": f"Technician: {j.professional.display_name}", "link": job_card_url(j)}
    e = Enquiry.objects.filter(reference__iexact=ref).first()
    if e and ok(e.phone):
        return {"kind": "enquiry", "reference": e.reference, "status": e.get_status_display(), "updated": e.updated_at,
                "detail": e.service.name if e.service_id else ""}
    c = CallbackRequest.objects.filter(reference__iexact=ref).first()
    if c and ok(c.phone):
        return {"kind": "callback", "reference": c.reference, "status": c.get_status_display(), "updated": c.updated_at,
                "detail": c.get_topic_display()}
    w = WarrantyClaim.objects.filter(reference__iexact=ref).select_related("job").first()
    if w and ok(w.phone):
        return {"kind": "warranty", "reference": w.reference, "status": w.get_status_display(), "updated": w.updated_at,
                "detail": w.resolution or f"Job {w.job.reference}",
                "link": job_card_url(w.repair_job) if w.repair_job else ""}
    s = PlanSubscription.objects.filter(reference__iexact=ref).select_related("plan").first()
    if s and ok(s.phone):
        nxt = f"Next visit: {s.next_visit_on:%d %b %Y}" if s.next_visit_on and s.status == "active" else ""
        return {"kind": "plan", "reference": s.reference, "status": s.get_status_display(), "updated": s.updated_at,
                "detail": f"{s.plan.name}. {nxt}".strip(), "link": job_card_url(s.current_job) if s.current_job else ""}
    r = PaymentReport.objects.filter(reference__iexact=ref).first()
    if r and ok(r.reporter_phone):
        return {"kind": "report", "reference": r.reference, "status": r.get_status_display(), "updated": r.updated_at, "detail": ""}
    return None
