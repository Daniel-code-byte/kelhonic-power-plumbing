"""Business rules for the technician network."""
import hashlib
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action

from .models import haversine_km
from .models import ContactEvent, FieldJob, JobUpdate, Payout, Professional, Town

ELECTRICAL = ("electrician", "both")
PLUMBING = ("plumber", "both")
RADII = (5, 10, 20, 50, 100, 300)


# ---------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------
SORTS = ("nearest", "rating", "jobs")


def search(*, profession="", point=None, radius_km=20, availability="", country=None, skill=None, sort="nearest"):
    """
    Nearby professionals for a customer location.

    Returns dicts sorted by status (available first) then distance. A
    professional matches when the customer is inside one of their service
    areas (town radius) or within the chosen search distance of it.
    Positions are approximate (service-area centre plus a fixed offset).
    """
    qs = Professional.objects.listed()
    if profession == "electrician":
        qs = qs.filter(profession__in=ELECTRICAL)
    elif profession == "plumber":
        qs = qs.filter(profession__in=PLUMBING)
    if country is not None:
        qs = qs.filter(employee__country=country)
    if skill is not None:
        qs = qs.filter(skills=skill)
    qs = qs.prefetch_related("skills", "qualifications").annotate(
        n_done=Count("jobs", filter=Q(jobs__status__in=["completed", "confirmed"]), distinct=True))
    results = []
    order = {"available": 0, "busy": 1, "offline": 2}
    for p in qs:
        status = p.live_status
        if availability and status != availability:
            continue
        if point is None:
            near = None
            area = p.areas.first()
            if not area:
                continue
            dist, approx = None, area.town.point
        else:
            near = p.nearest_area(point)
            if not near:
                continue
            area, dist, approx = near
            if dist > max(radius_km, area.radius_km) or dist > 500:
                continue
        rating, reviews = p.rating()
        results.append({
            "pro": p, "status": status, "distance": round(dist, 1) if dist is not None else None, "area": area,
            "lat": round(approx[0], 4), "lng": round(approx[1], 4), "rating": rating, "reviews": reviews,
            "jobs_done": p.n_done, "badges": p.verification_badges, "skills": [sk.name for sk in p.skills.all()][:4],
        })
    far = 9999
    keys = {
        "rating": lambda r: (order[r["status"]], -(r["rating"] or 0), -r["reviews"], r["distance"] if r["distance"] is not None else far),
        "jobs": lambda r: (order[r["status"]], -r["jobs_done"], r["distance"] if r["distance"] is not None else far),
    }
    results.sort(key=keys.get(sort, lambda r: (order[r["status"]], r["distance"] if r["distance"] is not None else far,
                                               r["pro"].display_name)))
    return results


def map_payload(results):
    return [{
        "name": r["pro"].display_name, "url": r["pro"].get_absolute_url(), "lat": r["lat"], "lng": r["lng"],
        "status": r["status"], "trade": "both" if r["pro"].profession == "both" else r["pro"].profession,
        "town": r["area"].town.name, "distance": r["distance"],
    } for r in results]


def visitor_hash(request):
    """Anonymous, daily-rotating visitor id (no IP stored)."""
    from apps.core.utils import get_client_ip
    raw = f"{get_client_ip(request)}|{request.META.get('HTTP_USER_AGENT', '')}|{timezone.localdate()}|{settings.SECRET_KEY[:16]}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def record_contact(request, professional, kind):
    """Count a view or tap once per visitor per day per kind."""
    v = visitor_hash(request)
    since = timezone.now() - timedelta(hours=24)
    if not ContactEvent.objects.filter(professional=professional, kind=kind, visitor=v, created_at__gte=since).exists():
        ContactEvent.objects.create(professional=professional, kind=kind, visitor=v)


# ---------------------------------------------------------------------------
# Field jobs: technician logs → office approves → customer pays → work → payout
# ---------------------------------------------------------------------------
def _client_for(job, user):
    from apps.clients.models import Client
    country = job.town.region.country
    phone_digits = "".join(c for c in job.customer_phone if c.isdigit())[-9:]
    existing = None
    if job.customer_email:
        existing = Client.objects.filter(is_archived=False, email__iexact=job.customer_email).first()
    if not existing and phone_digits:
        for c in Client.objects.filter(is_archived=False, phone__contains=phone_digits[-7:]):
            if "".join(ch for ch in c.phone if ch.isdigit()).endswith(phone_digits):
                existing = c
                break
    if existing:
        return existing
    return Client.objects.create(
        name=job.customer_name, email=job.customer_email, phone=job.customer_phone, country=country,
        county_state=job.town.region.name, city=job.town.name, physical_address=job.location_detail,
        notes=f"Created from field job {job.reference} logged by {job.professional.display_name}.", created_by=user,
    )


@transaction.atomic
def approve_job(job, user, *, items=None, tax_rate=None, discount=Decimal("0"), allow_work_before_payment=False,
                office_note="", request=None, send_email=True, warranty_months=None):
    """
    Turn a technician's job into an official Kelhonic quotation and invoice.
    The office can adjust the lines first. Returns the issued invoice.
    """
    from apps.invoices.services import invoice_from_quotation, issue_invoice
    from apps.quotations.models import Quotation, QuotationItem
    from apps.quotations.services import recalculate
    from apps.services.models import ServiceCategory

    job = FieldJob.objects.select_for_update().get(pk=job.pk)
    if job.status != FieldJob.Status.LOGGED:
        raise ValidationError("Only jobs waiting for approval can be approved.")
    lines = items if items is not None else [(i.description, i.quantity, i.unit, i.unit_price) for i in job.items.all()]
    lines = [ln for ln in lines if ln[0] and Decimal(ln[1]) > 0]
    if not lines or sum(Decimal(q) * Decimal(p) for _, q, _, p in lines) <= 0:
        raise ValidationError("Add at least one priced line before approving.")
    country = job.town.region.country
    category = ServiceCategory.objects.filter(line=job.service_type).first() or ServiceCategory.objects.first()
    client = _client_for(job, user)
    today = timezone.localdate()
    # Referral welcome discount and customer credits (paid for by Kelhonic, not taken from the technician's share)
    from .referrals import discount_for_job
    subtotal = sum((Decimal(q) * Decimal(p) for _, q, _, p in lines), Decimal("0"))
    promo, promo_note = discount_for_job(job, client, max(Decimal("0"), subtotal - (discount or Decimal("0"))))
    discount = (discount or Decimal("0")) + promo
    q = Quotation.objects.create(
        client=client, service_category=category, project_title=f"{job.get_service_type_display()} work — {job.reference}",
        project_location=f"{job.location_detail}, {job.town}", country=country, currency=country.currency,
        issue_date=today, expiry_date=today + timedelta(days=14), service_description=job.description,
        tax_rate=country.default_tax_rate if tax_rate is None else tax_rate, discount=discount or Decimal("0"),
        status=Quotation.Status.APPROVED, prepared_by=user, approved_by=user, approved_at=timezone.now(),
        payment_terms="Full payment to Kelhonic Power & Plumbing Solutions Ltd before work starts. Never pay the technician directly.",
    )
    QuotationItem.objects.bulk_create([QuotationItem(quotation=q, description=d[:300], quantity=Decimal(qty), unit=(u or "lot")[:30],
                                                     unit_price=Decimal(p), order=n) for n, (d, qty, u, p) in enumerate(lines)])
    recalculate(q)
    inv = invoice_from_quotation(q, user, due_days=3, request=request)
    inv.notes = (f"Field job {job.reference}. Technician: {job.professional.display_name}. "
                 "Pay only to Kelhonic Power & Plumbing Solutions Ltd using this invoice's payment link.")
    inv.save(update_fields=["notes", "updated_at"])
    issue_invoice(inv, user, request=request, send_email=send_email and bool(client.email))
    job.client, job.quotation, job.invoice = client, q, inv
    job.promo_discount = promo
    if promo:
        note_status(job, user, f"Discount applied: {inv.currency.code} {promo:,.2f} ({promo_note}).", visible=True)
    job.status = FieldJob.Status.APPROVED
    job.approved_by, job.approved_at = user, timezone.now()
    job.allow_work_before_payment = allow_work_before_payment
    job.office_note = office_note
    if warranty_months is not None:
        job.warranty_months = warranty_months
    elif not job.warranty_months:
        from apps.core.models import WebsiteSetting
        job.warranty_months = WebsiteSetting.load().default_warranty_months
    job.save()
    note_status(job, user, f"Office approved the price: {inv.currency.code} {inv.total:,.2f} (invoice {inv.number}).")
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=job,
               details={"to": "approved", "invoice": inv.number, "total": str(inv.total)})
    _tell_technician(job, f"Job {job.reference} approved", "Send the customer the payment link. Start work only after payment shows as received.")
    return inv


def reject_job(job, user, reason, request=None):
    if job.status != FieldJob.Status.LOGGED:
        raise ValidationError("Only jobs waiting for approval can be rejected.")
    job.status, job.office_note = FieldJob.Status.REJECTED, reason
    job.save(update_fields=["status", "office_note", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=job, details={"to": "rejected", "reason": reason})
    _tell_technician(job, f"Job {job.reference} not approved", reason)


def sync_payment(invoice):
    """Called whenever an invoice changes: a fully paid invoice unlocks the job for work."""
    if invoice.status != invoice.Status.PAID:
        return
    for job in FieldJob.objects.filter(invoice=invoice, paid_at__isnull=True).exclude(
            status__in=[FieldJob.Status.REJECTED, FieldJob.Status.CANCELLED]):
        job.paid_at = timezone.now()
        fields = ["paid_at", "updated_at"]
        if job.status == FieldJob.Status.APPROVED:
            job.status = FieldJob.Status.PAID
            fields.append("status")
            _tell_technician(job, f"Paid: {job.reference} — you can start", f"{job.customer_name} has paid Kelhonic in full.")
        job.save(update_fields=fields)
        note_status(job, None, f"Payment received in full (invoice {invoice.number}).")
        from .referrals import reward_referrer
        reward_referrer(job)


def complete_job(job, user, note="", photo=None, at=None):
    if not job.can_start_work or job.status in (FieldJob.Status.COMPLETED, FieldJob.Status.CONFIRMED):
        raise ValidationError("This job can't be marked complete yet.")
    job.status, job.completed_at, job.completion_note = FieldJob.Status.COMPLETED, at or timezone.now(), note
    if not job.started_at:
        job.started_at = job.completed_at
    if photo:
        job.completion_photo = photo
    job.save()
    note_status(job, user, "Work completed." + (f" {note}" if note else ""), photo=None, at=at)
    if job.customer_email:
        from apps.core.utils import send_templated_email
        transaction.on_commit(lambda: send_templated_email(
            f"Please confirm the work is done — {job.reference}", "emails/job_signoff_request.html",
            {"job": job, "card_url": job_card_url(job)}, job.customer_email))
    from apps.accounts.models import Role
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    notify_roles([Role.OPERATIONS_MANAGER, Role.MANAGING_DIRECTOR], category=Notification.Category.PROJECT,
                 title=f"Job completed: {job.reference}", message=f"{job.professional.display_name} — confirm and create the payout.",
                 link=f"/dashboard/network/jobs/{job.public_id}/")


def payout_amount(job):
    p = job.professional
    inv = job.invoice
    # Discounts Kelhonic pays for (referral rewards, credits) don't reduce the technician's share.
    base = (inv.subtotal - max(Decimal("0"), inv.discount - job.promo_discount)) if inv else job.proposed_total
    if job.source in ("contract", "callout") and job.contract_site_id and not inv:
        base = job.contract_site.contract.visit_value  # one visit's share of the contract
    if job.source == "plan" and inv:
        from apps.care.models import PlanSubscription
        sub = PlanSubscription.objects.filter(invoice=inv).select_related("plan").first()
        if sub:  # one visit's share of the yearly plan
            base = (base / sub.plan.visits_per_year).quantize(Decimal("0.01"))
    if p.pay_type == Professional.Pay.PERCENT:
        return (base * p.pay_rate / Decimal("100")).quantize(Decimal("0.01")), base, f"{p.pay_rate}% of {base:,.2f}"
    if p.pay_type == Professional.Pay.FIXED:
        return p.pay_rate.quantize(Decimal("0.01")), base, "Fixed rate per job"
    return Decimal("0.00"), base, "Salaried — no per-job payout"


@transaction.atomic
def confirm_job(job, user, request=None):
    """Office confirms the work. A payout is created only if the customer's invoice is fully paid."""
    job = FieldJob.objects.select_for_update().get(pk=job.pk)
    if job.status != FieldJob.Status.COMPLETED:
        raise ValidationError("Only completed jobs can be confirmed.")
    paid = job.invoice and job.invoice.status == job.invoice.Status.PAID
    contract_work = job.source in ("contract", "callout") and job.contract_site_id is not None
    job.status, job.confirmed_by, job.confirmed_at = FieldJob.Status.CONFIRMED, user, timezone.now()
    job.save(update_fields=["status", "confirmed_by", "confirmed_at", "updated_at"])
    payout = None
    if (paid or contract_work) and not hasattr(job, "payout"):
        amount, base, basis = payout_amount(job)
        currency = job.invoice.currency if job.invoice_id else job.contract_site.contract.currency
        payout = Payout.objects.create(professional=job.professional, job=job, currency=currency,
                                       job_amount=base, amount=amount, basis=basis,
                                       status=Payout.Status.PENDING if amount > 0 else Payout.Status.CANCELLED)
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=job, details={"to": "confirmed", "payout": str(payout.amount) if payout else "none"})
    send_review_request(job)
    return payout


def mark_payout_paid(payout, user, method, reference, request=None):
    if payout.status != Payout.Status.PENDING:
        raise ValidationError("This payout is not waiting to be paid.")
    if payout.mpesa_status == "sent":
        raise ValidationError("This payout was sent by M-Pesa and is waiting for the result. Don't pay it twice.")
    if not (payout.job.invoice and payout.job.invoice.status == payout.job.invoice.Status.PAID):
        raise ValidationError("The customer's invoice is not fully paid, so the technician can't be paid yet.")
    payout.status, payout.method, payout.transaction_reference = Payout.Status.PAID, method, reference
    payout.paid_at, payout.paid_by = timezone.now(), user
    payout.save()
    log_action(AuditLog.Action.PAYMENT_RECORDED, request=request, user=user, obj=payout, details={"payout": str(payout.amount)})
    _tell_technician(payout.job, f"You've been paid for {payout.job.reference}", f"{payout.currency.symbol} {payout.amount:,.2f} via {method}.")


def review_token(job):
    from django.core import signing
    return signing.dumps(str(job.public_id), salt="job-review")


def review_url(job):
    from django.urls import reverse
    return settings.SITE_URL.rstrip("/") + reverse("network:review", args=[review_token(job)])


def send_review_request(job):
    """Optional email (not part of the service), so it respects unsubscribes and carries an unsubscribe link."""
    from apps.core.utils import send_templated_email
    from apps.privacy import services as privacy
    if job.customer_email and job.invoice and job.invoice.status == job.invoice.Status.PAID \
            and not privacy.opted_out(job.customer_email):
        send_templated_email(f"How did {job.professional.display_name} do? ({job.reference})", "emails/review_request.html",
                             {"job": job, "review_url": review_url(job),
                              "google_url": __import__("apps.network.reviews", fromlist=["google_link"]).google_link(job, "email", absolute=True),
                              "unsubscribe_url": privacy.unsubscribe_url(job.customer_email)},
                             job.customer_email, headers=privacy.list_unsubscribe_headers(job.customer_email))


def _tell_technician(job, title, message):
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_users
    user = job.professional.employee.user
    if user:
        transaction.on_commit(lambda: notify_users([user], category=Notification.Category.PROJECT, title=title, message=message,
                                                   link=f"/dashboard/field/jobs/{job.public_id}/"))


# ---------------------------------------------------------------------------
# Integrity: spot work that never reaches the office
# ---------------------------------------------------------------------------
def integrity_report(days=30, min_contacts=5, min_ratio=Decimal("0.15")):
    since = timezone.now() - timedelta(days=days)
    rows = []
    for p in Professional.objects.select_related("employee").annotate(
        n_views=Count("contacts", filter=Q(contacts__kind="view", contacts__created_at__gte=since), distinct=True),
        n_calls=Count("contacts", filter=Q(contacts__kind="call", contacts__created_at__gte=since), distinct=True),
        n_whatsapps=Count("contacts", filter=Q(contacts__kind="whatsapp", contacts__created_at__gte=since), distinct=True),
        n_logged=Count("jobs", filter=Q(jobs__created_at__gte=since), distinct=True),
        n_paid=Count("jobs", filter=Q(jobs__created_at__gte=since, jobs__status__in=["paid", "completed", "confirmed"]), distinct=True),
        n_reports=Count("reports", filter=Q(reports__created_at__gte=since), distinct=True),
    ):
        contacts = p.n_calls + p.n_whatsapps
        ratio = (Decimal(p.n_logged) / contacts) if contacts else None
        flag = bool(p.n_reports) or (contacts >= min_contacts and (ratio or 0) < min_ratio)
        rows.append({"pro": p, "views": p.n_views, "calls": p.n_calls, "whatsapps": p.n_whatsapps, "contacts": contacts,
                     "logged": p.n_logged, "paid": p.n_paid, "reports": p.n_reports,
                     "ratio": round(ratio * 100) if ratio is not None else None, "flag": flag})
    rows.sort(key=lambda r: (not r["flag"], -r["contacts"]))
    return rows


def towns_for(country_code=None, region_id=None):
    qs = Town.objects.select_related("region", "region__country")
    if country_code:
        qs = qs.filter(region__country__code=country_code)
    if region_id:
        qs = qs.filter(region_id=region_id)
    return qs


# ---------------------------------------------------------------------------
# Dispatch, scheduling and progress
# ---------------------------------------------------------------------------
def note_status(job, user, text, photo=None, kind=JobUpdate.Kind.STATUS, visible=True, author_label="", at=None):
    upd = JobUpdate.objects.create(job=job, author=user if (user and user.pk) else None, kind=kind, text=text[:2000],
                                   photo=photo or "", visible_to_customer=visible, author_label=author_label)
    if at:
        _backdate(upd, at)
    return upd


def _backdate(update, at):
    """Give an update sent late from the phone's offline queue the time it really happened."""
    JobUpdate.objects.filter(pk=update.pk).update(created_at=at, recorded_offline=True)
    update.created_at, update.recorded_offline = at, True


CONFLICT_WINDOW = timedelta(hours=2)


def schedule_conflicts(professional, when, exclude=None):
    """Open jobs for this technician scheduled within two hours of `when`."""
    if not when:
        return []
    qs = FieldJob.objects.filter(professional=professional, scheduled_for__gte=when - CONFLICT_WINDOW,
                                 scheduled_for__lte=when + CONFLICT_WINDOW).exclude(
        status__in=[FieldJob.Status.CONFIRMED, FieldJob.Status.REJECTED, FieldJob.Status.CANCELLED, FieldJob.Status.COMPLETED])
    if exclude:
        qs = qs.exclude(pk=exclude.pk)
    return list(qs.order_by("scheduled_for"))


@transaction.atomic
def dispatch_job(*, professional, user, customer_name, customer_phone, town, location_detail, description, service_type,
                 customer_email="", scheduled_for=None, office_note="", source="office", repeat_of=None, request=None):
    """The office assigns a job to a technician, who visits, assesses and prices it."""
    if not professional.is_public and not professional.is_approved:
        raise ValidationError("Only verified technicians can be assigned jobs.")
    job = FieldJob.objects.create(
        professional=professional, service_type=service_type, customer_name=customer_name, customer_phone=customer_phone,
        customer_email=customer_email, town=town, location_detail=location_detail, description=description,
        status=FieldJob.Status.ASSIGNED, source=source, assigned_by=user if (user and user.pk) else None,
        scheduled_for=scheduled_for, office_note=office_note, repeat_of=repeat_of)
    when = f" on {timezone.localtime(scheduled_for):%a %d %b at %H:%M}" if scheduled_for else ""
    note_status(job, user, f"Assigned to {professional.display_name}{when}.")
    log_action(AuditLog.Action.CREATED, request=request, user=user, obj=job,
               details={"assigned_to": professional.display_name, "scheduled_for": scheduled_for.isoformat() if scheduled_for else None})
    _tell_technician(job, f"New job assigned: {job.reference}",
                     f"{customer_name} · {town.name}{when}. Visit, assess and send your price for approval.")
    if customer_email:
        from apps.core.utils import send_templated_email
        transaction.on_commit(lambda: send_templated_email(
            f"Your Kelhonic job card — {job.reference}", "emails/job_card_link.html",
            {"job": job, "card_url": job_card_url(job)}, customer_email))
    return job


@transaction.atomic
def submit_assessment(job, user, *, assessment, items, request=None):
    """Technician prices an assigned job; it then waits for office approval like any logged job."""
    from .models import FieldJobItem
    job = FieldJob.objects.select_for_update().get(pk=job.pk)
    if job.status != FieldJob.Status.ASSIGNED:
        raise ValidationError("This job has already been priced.")
    if not items:
        raise ValidationError("Add at least one priced line.")
    items = list(items)
    req = getattr(job, "job_request", None)
    if req is not None and req.surcharge_percent:   # the night/Sunday rate the customer saw when booking
        from .pricing import surcharge_line
        extra = surcharge_line(items, req.surcharge_percent, req.surcharge_label.split(" +")[0])
        if extra:
            items.append(extra)
    job.items.all().delete()
    FieldJobItem.objects.bulk_create([FieldJobItem(job=job, description=d, quantity=q, unit=u, unit_price=p, order=n)
                                      for n, (d, q, u, p) in enumerate(items)])
    job.assessment, job.status = assessment, FieldJob.Status.LOGGED
    job.save(update_fields=["assessment", "status", "updated_at"])
    note_status(job, user, "Technician assessed the job and sent a price to the office.")
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=job, details={"to": "logged", "total": str(job.proposed_total)})
    _tell_office(f"Field job to approve: {job.reference}",
                 f"{job.professional.display_name} · {job.customer_name} · {job.currency.code} {job.proposed_total:,.2f}", job)


def reschedule(job, user, when, request=None):
    job.scheduled_for = when
    job.save(update_fields=["scheduled_for", "updated_at"])
    note_status(job, user, f"Visit scheduled for {timezone.localtime(when):%a %d %b, %H:%M}." if when else "Visit time cleared.")
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=job, details={"scheduled_for": when.isoformat() if when else None})
    if when:
        _tell_technician(job, f"Visit time for {job.reference}", f"{timezone.localtime(when):%a %d %b at %H:%M} · {job.town.name}")


def reassign(job, professional, user, request=None):
    if not job.is_open or job.status in (FieldJob.Status.COMPLETED,):
        raise ValidationError("Only open jobs can be reassigned.")
    old = job.professional
    job.professional = professional
    job.save(update_fields=["professional", "updated_at"])
    note_status(job, user, f"Reassigned from {old.display_name} to {professional.display_name}.", visible=True)
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=job, details={"from": old.display_name, "to": professional.display_name})
    _tell_technician(job, f"Job assigned to you: {job.reference}", f"{job.customer_name} · {job.town.name}")


def start_work(job, user, request=None, at=None):
    if not job.can_start_work or job.status in (FieldJob.Status.IN_PROGRESS, FieldJob.Status.COMPLETED, FieldJob.Status.CONFIRMED):
        raise ValidationError("Work can only start once the job is paid (or the office allows it).")
    if not job.arrived_at:
        check_in(job, user, request=request, at=at)
    job.status, job.started_at = FieldJob.Status.IN_PROGRESS, at or timezone.now()
    job.save(update_fields=["status", "started_at", "updated_at"])
    note_status(job, user, "Work started.", at=at)
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=job, details={"to": "in_progress"})


def add_update(job, user, *, kind, text="", photo=None, visible=True, at=None):
    if not job.is_open:
        raise ValidationError("This job is closed.")
    if not text and not photo:
        raise ValidationError("Write a note or add a photo.")
    upd = JobUpdate.objects.create(job=job, author=user, kind=kind, text=text[:2000], photo=photo or "", visible_to_customer=visible)
    if at:
        _backdate(upd, at)
    if kind == JobUpdate.Kind.ISSUE:
        _tell_office(f"Problem reported on {job.reference}", f"{job.professional.display_name}: {text[:150]}", job)
    return upd


# ---------------------------------------------------------------------------
# Digital job card (customer link): approve the price, follow progress, sign off
# ---------------------------------------------------------------------------
def job_card_token(job):
    from django.core import signing
    return signing.dumps(str(job.public_id), salt="job-card")


def job_from_card_token(token, max_age_days=730):
    from django.core import signing
    try:
        pid = signing.loads(token, salt="job-card", max_age=max_age_days * 86400)
    except signing.BadSignature:
        return None
    return FieldJob.objects.select_related("professional", "town__region__country", "invoice", "invoice__currency").filter(
        public_id=pid).first()


def job_card_url(job):
    from django.urls import reverse
    return settings.SITE_URL.rstrip("/") + reverse("network:job_card", args=[job_card_token(job)])


def customer_approve(job, name):
    if job.status not in (FieldJob.Status.APPROVED, FieldJob.Status.PAID) or job.customer_approved_at:
        raise ValidationError("There is no price waiting for your approval.")
    job.customer_approved_at = timezone.now()
    job.save(update_fields=["customer_approved_at", "updated_at"])
    note_status(job, None, f"Customer accepted the price ({name}).", kind=JobUpdate.Kind.CUSTOMER, author_label=name or "Customer")


def customer_signoff(job, name, note=""):
    if job.status != FieldJob.Status.COMPLETED or job.customer_signed_off_at:
        raise ValidationError("This job isn't waiting for your confirmation.")
    job.customer_signed_off_at, job.customer_signoff_name, job.customer_signoff_note = timezone.now(), name[:120], note[:2000]
    job.save(update_fields=["customer_signed_off_at", "customer_signoff_name", "customer_signoff_note", "updated_at"])
    note_status(job, None, "Customer confirmed the work is done." + (f" \"{note[:300]}\"" if note else ""),
                kind=JobUpdate.Kind.CUSTOMER, author_label=name or "Customer")
    _tell_office(f"Customer signed off {job.reference}", f"{name} confirmed the work. You can confirm the job and the payout.", job)


def customer_dispute(job, name, text):
    """The customer says something isn't right. Before confirmation it's a dispute; after, it goes to warranty."""
    if not text.strip():
        raise ValidationError("Please describe the problem.")
    job.disputed_at = timezone.now()
    job.save(update_fields=["disputed_at", "updated_at"])
    note_status(job, None, f"Customer reported a problem: {text[:500]}", kind=JobUpdate.Kind.ISSUE, author_label=name or "Customer")
    _tell_office(f"Customer reported a problem: {job.reference}", f"{name}: {text[:150]}", job)


def _tell_office(title, message, job):
    from apps.accounts.models import Role
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    transaction.on_commit(lambda: notify_roles([Role.OPERATIONS_MANAGER, Role.MANAGING_DIRECTOR], category=Notification.Category.PROJECT,
                                               title=title[:200], message=message, link=f"/dashboard/network/jobs/{job.public_id}/"))


def suggest_technicians(*, trade, town, when=None, limit=8):
    """Verified technicians covering a town for a trade, best first: free at that time, available now, rated, nearest."""
    profession = "electrician" if trade == "electrical" else "plumber"
    results = search(profession=profession, point=town.point, radius_km=100, country=town.region.country)
    out = []
    for r in results:
        p = r["pro"]
        clash = schedule_conflicts(p, when) if when else []
        rating, n = p.rating()
        out.append({**r, "clash": clash, "rating": rating, "reviews": n,
                    "open_jobs": p.jobs.exclude(status__in=["confirmed", "rejected", "cancelled"]).count()})
    order = {"available": 0, "busy": 1, "offline": 2}
    out.sort(key=lambda x: (bool(x["clash"]), order[x["status"]], x["open_jobs"], x["distance"] or 999))
    return out[:limit]


# ---------------------------------------------------------------------------
# On my way, live location and arrival check-in
# ---------------------------------------------------------------------------
ARRIVAL_STATUSES = (FieldJob.Status.LOGGED, FieldJob.Status.ASSIGNED, FieldJob.Status.APPROVED, FieldJob.Status.PAID,
                    FieldJob.Status.IN_PROGRESS)
AVG_SPEED_KMH = 30      # mixed town and rural roads
ROAD_FACTOR = 1.3       # roads are longer than straight lines


def _point(lat, lng, acc=None):
    try:
        lat, lng = float(lat), float(lng)
    except (TypeError, ValueError):
        raise ValidationError("Location not received.")
    if not (-90 <= lat <= 90 and -180 <= lng <= 180) or (lat == 0 and lng == 0):
        raise ValidationError("That location isn't valid.")
    try:
        acc = max(0, min(int(float(acc)), 100000)) if acc not in (None, "") else None
    except (TypeError, ValueError):
        acc = None
    return Decimal(str(round(lat, 6))), Decimal(str(round(lng, 6))), acc


def on_my_way(job, user, request=None):
    if job.status not in ARRIVAL_STATUSES or job.arrived_at:
        raise ValidationError("You can only head to a job that's open and not checked in yet.")
    job.en_route_at = timezone.now()
    job.save(update_fields=["en_route_at", "updated_at"])
    note_status(job, user, "Technician is on the way.")
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=job, details={"to": "on_the_way"})
    from .dispatch import on_my_way as tell_customer
    tell_customer(job)
    return job


def live_update(job, lat, lng, acc=None):
    """Store the technician's latest position while on the way. Only one point is kept; nothing after arrival."""
    if not job.en_route_at or job.arrived_at or job.status not in ARRIVAL_STATUSES:
        return False
    job.live_lat, job.live_lng, job.live_accuracy_m = _point(lat, lng, acc)
    job.live_updated_at = timezone.now()
    job.save(update_fields=["live_lat", "live_lng", "live_accuracy_m", "live_updated_at"])
    from .dispatch import on_live_update
    on_live_update(job)
    return True


def check_in(job, user, lat=None, lng=None, acc=None, request=None, at=None):
    """Record arrival with the phone's location (or without, if the phone can't give one).

    `at` is the real arrival time when the check-in was saved on the phone without signal and sent later."""
    if job.arrived_at:
        raise ValidationError("You've already checked in on this job.")
    if job.status not in ARRIVAL_STATUSES:
        raise ValidationError("This job isn't open.")
    job.arrived_at = at or timezone.now()
    job.arrival_offline = bool(at)
    if lat not in (None, "") and lng not in (None, ""):
        job.arrival_lat, job.arrival_lng, job.arrival_accuracy_m = _point(lat, lng, acc)
        job.arrival_method = "gps"
        site = job.site_point
        if site:
            job.arrival_distance_km = Decimal(str(round(haversine_km((float(job.arrival_lat), float(job.arrival_lng)), site[:2]), 2)))
    else:
        job.arrival_method = "none"
    # Stop sharing: the live point is deleted on arrival.
    job.live_lat = job.live_lng = job.live_accuracy_m = job.live_updated_at = None
    job.save(update_fields=["arrived_at", "arrival_offline", "arrival_lat", "arrival_lng", "arrival_accuracy_m", "arrival_method",
                            "arrival_distance_km", "live_lat", "live_lng", "live_accuracy_m", "live_updated_at", "updated_at"])
    if job.arrival_method == "gps":
        where = f" ({job.arrival_distance_km} km from the site)" if job.arrival_distance_km is not None else ""
        note_status(job, user, f"Technician arrived{where}.", at=at)
    else:
        note_status(job, user, "Technician arrived (phone location unavailable).", at=at)
    if job.arrival_ok is False:
        _tell_office(f"Check-in far from site on {job.reference}",
                     f"{job.professional.display_name} checked in {job.arrival_distance_km} km from the site.", job)
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=job,
               details={"to": "arrived", "method": job.arrival_method, "distance_km": str(job.arrival_distance_km or ""),
                        "offline": bool(at)})
    from .dispatch import on_arrival
    on_arrival(job)
    return job


def live_view(job):
    """What the customer's job card shows while the technician travels. Coordinates rounded to ~10 m."""
    site = job.site_point
    out = {"live": job.is_live, "arrived": bool(job.arrived_at),
           "arrived_at": timezone.localtime(job.arrived_at).strftime("%H:%M") if job.arrived_at else None,
           "site": [round(site[0], 5), round(site[1], 5)] if site else None}
    if job.is_live:
        here = (float(job.live_lat), float(job.live_lng))
        out.update(tech=[round(here[0], 4), round(here[1], 4)], updated=timezone.localtime(job.live_updated_at).strftime("%H:%M"),
                   seconds_ago=int((timezone.now() - job.live_updated_at).total_seconds()))
        if site:
            km = haversine_km(here, site[:2]) * ROAD_FACTOR
            out.update(km=round(km, 1), eta_min=max(1, round(km / AVG_SPEED_KMH * 60)))
    return out
