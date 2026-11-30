"""
"Request a technician now".

1. A customer sends a request with their location (network:request).
2. The nearest available, verified technicians for that trade get an offer at the same time (REQUEST_NOW["per_round"]),
   by phone alert and in the field app. Each offer lasts REQUEST_NOW["offer_seconds"].
3. The first to accept gets the job: a normal FieldJob is created (source "booking"), marked "on the way", and the
   customer's page turns into the live job card with the technician's position and arrival time. The other offers
   are withdrawn.
4. If nobody accepts in time, the next nearest technicians are asked, searching further each round
   (REQUEST_NOW["radii_km"]). When the rounds run out, the office is alerted to call the customer.

There is no background worker: every poll from the customer's page or a technician's field app calls advance(),
which expires old offers and sends the next round. Both pages poll every few seconds while open, and the
monitor command also calls advance_all() as a safety net.

Distances use the technician's phone position when it's fresh (they're Available with the field app open), otherwise
their nearest service area. The customer's exact address and phone are only shown to the technician who accepts.
"""
import logging
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action

from .models import FieldJob, JobOffer, JobRequest, Professional, Town, haversine_km

logger = logging.getLogger(__name__)


def cfg(key):
    return settings.REQUEST_NOW[key]


# ---------------------------------------------------------------------------
# Location helpers
# ---------------------------------------------------------------------------
def nearest_town(point, max_km=150):
    """The town on our map closest to a point, or None if we don't cover the area."""
    lat, lng = point
    box = Town.objects.filter(latitude__range=(lat - 2, lat + 2), longitude__range=(lng - 2, lng + 2)).select_related("region__country")
    towns = list(box) or list(Town.objects.select_related("region__country"))
    best = None
    for t in towns:
        d = haversine_km(point, t.point)
        if best is None or d < best[1]:
            best = (t, d)
    if not best or best[1] > max_km:
        return None
    return best[0]


def _fresh_position(pro):
    if pro.last_located_at and pro.last_lat is not None and \
            timezone.now() - pro.last_located_at <= timedelta(minutes=cfg("location_fresh_minutes")):
        return float(pro.last_lat), float(pro.last_lng)
    return None


def distance_to(pro, point):
    """(km, from_live_position) from a technician to a point, or (None, False) if they don't cover it at all."""
    here = _fresh_position(pro)
    if here:
        return haversine_km(here, point), True
    near = pro.nearest_area(point)
    if not near:
        return None, False
    return near[1], False


def update_position(pro, lat, lng):
    """The field app reports where an Available technician is. Ignored unless they're Available."""
    from .services import _point
    if pro.live_status != Professional.Status.AVAILABLE:
        return False
    pro.last_lat, pro.last_lng, _ = _point(lat, lng)
    pro.last_located_at = timezone.now()
    pro.save(update_fields=["last_lat", "last_lng", "last_located_at"])
    return True


# ---------------------------------------------------------------------------
# Matching and rounds
# ---------------------------------------------------------------------------
def candidates(req, radius_km):
    """Available, verified technicians for the trade within radius_km, nearest first, not already asked and not
    holding another live offer."""
    now = timezone.now()
    busy_with_offer = JobOffer.objects.filter(professional=OuterRef("pk"), status=JobOffer.Status.PENDING, expires_at__gt=now)
    qs = (Professional.objects.listed()
          .filter(profession__in=req.profession_codes, employee__country=req.town.region.country,
                  employee__user__is_active=True)
          .exclude(offers__request=req)
          .annotate(has_offer=Exists(busy_with_offer)).filter(has_offer=False))
    out = []
    for pro in qs:
        if pro.live_status != Professional.Status.AVAILABLE:
            continue
        km, live = distance_to(pro, req.point)
        if km is None or km > radius_km:
            continue
        out.append((pro, km, live))
    out.sort(key=lambda x: (x[1], x[0].display_name))
    return out


def _send_round(req):
    """Ask the next nearest technicians. Moves outwards until someone is found or the rounds run out."""
    radii = cfg("radii_km")
    while req.round < len(radii):
        req.round += 1
        found = candidates(req, radii[req.round - 1])[: cfg("per_round")]
        if found:
            req.save(update_fields=["round", "updated_at"])
            expires = timezone.now() + timedelta(seconds=cfg("offer_seconds"))
            offers = [JobOffer.objects.create(request=req, professional=p, round=req.round, expires_at=expires,
                                              distance_km=Decimal(str(round(km, 2))), distance_from_live=live)
                      for p, km, live in found]
            for o in offers:
                _alert_technician(o)
            return True
    req.status = JobRequest.Status.NO_TECHNICIAN
    req.closed_at = timezone.now()
    req.save(update_fields=["round", "status", "closed_at", "updated_at"])
    _alert_office_no_technician(req)
    _alert_customer(req, "We're calling you",
                    "Our technicians nearby are all busy right now. Kelhonic's office will call you shortly.")
    return False


def advance(req):
    """Expire unanswered offers and send the next round if needed. Safe to call as often as you like."""
    if req.status != JobRequest.Status.SEARCHING:
        return req
    with transaction.atomic():
        req = JobRequest.objects.select_for_update().select_related("town__region__country").get(pk=req.pk)
        if req.status != JobRequest.Status.SEARCHING:
            return req
        now = timezone.now()
        req.offers.filter(status=JobOffer.Status.PENDING, expires_at__lte=now).update(
            status=JobOffer.Status.EXPIRED, responded_at=now)
        if not req.offers.filter(status=JobOffer.Status.PENDING).exists():
            _send_round(req)
    return req


def advance_all():
    """Safety net for the scheduled monitor: move along any request nobody is watching."""
    n = 0
    for req in JobRequest.objects.filter(status=JobRequest.Status.SEARCHING):
        advance(req)
        n += 1
    return n


# ---------------------------------------------------------------------------
# Customer actions
# ---------------------------------------------------------------------------
@transaction.atomic
def create_request(*, service_type, description, customer_name, customer_phone, lat, lng, location_detail,
                   customer_email="", accuracy=None, ip_address=None):
    from .services import _point
    lat_d, lng_d, acc = _point(lat, lng, accuracy)
    town = nearest_town((float(lat_d), float(lng_d)))
    if town is None:
        raise ValidationError("Sorry, we don't work in that area yet. Please call us to check.")
    digits = "".join(c for c in customer_phone if c.isdigit())[-9:]
    if digits and JobRequest.objects.filter(status=JobRequest.Status.SEARCHING, customer_phone__endswith=digits).exists():
        raise ValidationError("You already have a request we're working on. Please wait for it, or cancel it first.")
    req = JobRequest.objects.create(
        service_type=service_type, description=description.strip(), customer_name=customer_name.strip(),
        customer_phone=customer_phone.strip(), customer_email=(customer_email or "").strip().lower(),
        lat=lat_d, lng=lng_d, accuracy_m=acc, location_detail=location_detail.strip(), town=town, ip_address=ip_address)
    log_action(AuditLog.Action.CREATED, obj=req, details={"service": service_type, "town": town.name})
    _send_round(req)
    return req


@transaction.atomic
def cancel(req, reason=""):
    req = JobRequest.objects.select_for_update().get(pk=req.pk)
    now = timezone.now()
    if req.status == JobRequest.Status.SEARCHING:
        req.offers.filter(status=JobOffer.Status.PENDING).update(status=JobOffer.Status.WITHDRAWN, responded_at=now)
    elif req.status == JobRequest.Status.ACCEPTED:
        job = req.field_job
        if job and (job.arrived_at or job.status not in (FieldJob.Status.ASSIGNED,)):
            raise ValidationError("Your technician has already arrived or started. Please call them or Kelhonic to cancel.")
        if job:
            from .services import _tell_technician, note_status
            job.status = FieldJob.Status.CANCELLED
            job.save(update_fields=["status", "updated_at"])
            note_status(job, None, "Cancelled by the customer before arrival.", author_label="Customer")
            _tell_technician(job, f"Request cancelled: {job.reference}", f"{req.customer_name} cancelled. You're available again.")
            if req.accepted_by and req.accepted_by.status == Professional.Status.BUSY:
                req.accepted_by.set_status(Professional.Status.AVAILABLE)
    else:
        raise ValidationError("This request is already closed.")
    req.status = JobRequest.Status.CANCELLED
    req.closed_at, req.cancel_reason = now, reason[:250]
    req.save(update_fields=["status", "closed_at", "cancel_reason", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, obj=req, details={"to": "cancelled"})
    return req


def save_customer_push(req, endpoint, p256dh, auth):
    if not endpoint.startswith("https://") or not p256dh or not auth:
        raise ValidationError("That alert subscription isn't valid.")
    req.push_endpoint, req.push_p256dh, req.push_auth = endpoint[:600], p256dh[:200], auth[:100]
    req.save(update_fields=["push_endpoint", "push_p256dh", "push_auth", "updated_at"])


# ---------------------------------------------------------------------------
# Technician actions
# ---------------------------------------------------------------------------
def offers_for(pro):
    """Live offers for a technician (moving their requests along first)."""
    for req in JobRequest.objects.filter(offers__professional=pro, offers__status=JobOffer.Status.PENDING,
                                         status=JobRequest.Status.SEARCHING).distinct():
        advance(req)
    return list(JobOffer.objects.filter(professional=pro, status=JobOffer.Status.PENDING, expires_at__gt=timezone.now(),
                                        request__status=JobRequest.Status.SEARCHING).select_related("request__town"))


def accept(offer, pro, request=None):
    """First to accept wins. Creates the job and puts the technician on the way."""
    from .services import dispatch_job, note_status
    with transaction.atomic():
        offer = JobOffer.objects.select_for_update().select_related("request").get(pk=offer.pk)
        req = JobRequest.objects.select_for_update().select_related("town").get(pk=offer.request_id)
        if offer.professional_id != pro.pk:
            raise ValidationError("This offer isn't yours.")
        if req.status != JobRequest.Status.SEARCHING or offer.status != JobOffer.Status.PENDING:
            raise ValidationError("Another technician has already taken this job, or it was cancelled.")
        now = timezone.now()
        if offer.expires_at <= now:
            offer.status, offer.responded_at = JobOffer.Status.EXPIRED, now
            offer.save(update_fields=["status", "responded_at"])
            raise ValidationError("This offer has expired.")
        user = pro.employee.user
        job = dispatch_job(professional=pro, user=user, customer_name=req.customer_name, customer_phone=req.customer_phone,
                           customer_email=req.customer_email, town=req.town, location_detail=req.location_detail,
                           description=req.description, service_type=req.service_type, source="booking",
                           office_note=f"Customer request {req.reference} (Request a technician now).", request=request)
        job.site_lat, job.site_lng = req.lat, req.lng
        job.en_route_at = now
        if _fresh_position(pro):
            job.live_lat, job.live_lng, job.live_updated_at = pro.last_lat, pro.last_lng, now
        job.save(update_fields=["site_lat", "site_lng", "en_route_at", "live_lat", "live_lng", "live_updated_at", "updated_at"])
        note_status(job, user, "Accepted the customer's request and is on the way.")
        offer.status, offer.responded_at = JobOffer.Status.ACCEPTED, now
        offer.save(update_fields=["status", "responded_at"])
        req.offers.filter(status=JobOffer.Status.PENDING).exclude(pk=offer.pk).update(
            status=JobOffer.Status.WITHDRAWN, responded_at=now)
        req.status, req.accepted_by, req.accepted_at, req.field_job = JobRequest.Status.ACCEPTED, pro, now, job
        req.save(update_fields=["status", "accepted_by", "accepted_at", "field_job", "updated_at"])
        pro.set_status(Professional.Status.BUSY)
        log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=req,
                   details={"to": "accepted", "technician": pro.display_name, "job": job.reference})
        _alert_customer(req, f"{pro.display_name} is on the way",
                        f"Your {req.get_service_type_display().lower()} technician accepted. Tap to follow them on the map.")
    return job


def decline(offer, pro):
    with transaction.atomic():
        offer = JobOffer.objects.select_for_update().get(pk=offer.pk)
        if offer.professional_id != pro.pk:
            raise ValidationError("This offer isn't yours.")
        if offer.status == JobOffer.Status.PENDING:
            offer.status, offer.responded_at = JobOffer.Status.DECLINED, timezone.now()
            offer.save(update_fields=["status", "responded_at"])
    return advance(offer.request)


# ---------------------------------------------------------------------------
# Hooks from the live tracking (services.live_update / check_in)
# ---------------------------------------------------------------------------
def on_live_update(job):
    """Send the customer an 'almost there' alert once, when the estimate drops to a few minutes."""
    req = getattr(job, "job_request", None)
    if not req or req.near_notified_at or job.arrived_at:
        return
    from .services import live_view
    eta = live_view(job).get("eta_min")
    if eta is not None and eta <= cfg("near_alert_minutes"):
        req.near_notified_at = timezone.now()
        req.save(update_fields=["near_notified_at"])
        _alert_customer(req, "Your technician is almost there", f"{job.professional.display_name} is about {eta} min away.")


def on_arrival(job):
    req = getattr(job, "job_request", None)
    if req:
        _alert_customer(req, "Your technician has arrived", f"{job.professional.display_name} is at your location.")


# ---------------------------------------------------------------------------
# Alerts
# ---------------------------------------------------------------------------
def _alert_technician(offer):
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_users
    req, pro = offer.request, offer.professional
    user = pro.employee.user
    if not user:
        return
    title = f"New {req.get_service_type_display().lower()} request, {offer.distance_km:.1f} km away"
    body = f"{req.town.name}: {req.description[:120]}. Accept within {cfg('offer_seconds')} seconds."
    transaction.on_commit(lambda: notify_users(
        [user], category=Notification.Category.PROJECT, title=title, message=body, link="/dashboard/field/",
        push_tag="kp-offer", urgent=True, ttl=cfg("offer_seconds")))


def _alert_office_no_technician(req):
    from apps.accounts.models import Role
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    transaction.on_commit(lambda: notify_roles(
        [Role.OPERATIONS_MANAGER, Role.MANAGING_DIRECTOR],
        category=Notification.Category.CALLBACK, title=f"Call this customer: no technician free ({req.reference})",
        message=f"{req.customer_name} {req.customer_phone} needs {req.get_service_type_display().lower()} help near "
                f"{req.town.name}. No available technician accepted.",
        link=f"/dashboard/network/requests/{req.public_id}/"))


def _alert_customer(req, title, body):
    """Phone alert (if the customer allowed it) and email (if they gave one)."""
    url = req.get_absolute_url()
    if req.push_endpoint:
        from apps.notifications.services import _payload, deliver_push, push_enabled
        if push_enabled():
            payload = _payload(title, body, url, tag=f"kp-req-{req.pk}")
            endpoint, p256dh, auth, pk = req.push_endpoint, req.push_p256dh, req.push_auth, req.pk

            def send():
                if deliver_push(endpoint, p256dh, auth, payload, urgent=True) == "gone":
                    JobRequest.objects.filter(pk=pk).update(push_endpoint="", push_p256dh="", push_auth="")
            transaction.on_commit(send)
    if req.customer_email:
        from apps.core.utils import send_templated_email
        site = settings.SITE_URL.rstrip("/")
        email, ctx = req.customer_email, {"title": title, "message": body, "link": site + url, "req": req}
        transaction.on_commit(lambda: send_templated_email(f"{title} — {req.reference}", "emails/job_request_update.html", ctx, email))
