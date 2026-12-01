"""
"Request a technician" — now, or booked for later.

Now:
1. A customer sends a request with their location (network:request).
2. The nearest available, verified technicians for that trade get an offer at the same time (REQUEST_NOW["per_round"]),
   by phone alert and in the field app. Each offer lasts REQUEST_NOW["offer_seconds"].
3. The first to accept gets the job: a normal FieldJob is created (source "booking"), marked "on the way", and the
   customer's page turns into the live job card with the technician's position and arrival time. The other offers
   are withdrawn.
4. If nobody accepts in time, the next nearest technicians are asked, searching further each round
   (REQUEST_NOW["radii_km"]). When the rounds run out, the office is alerted to call the customer.

Booked for later:
* The customer picks a day and a two-hour slot. The request waits (status SCHEDULED) until the evening before
  (REQUEST_NOW["booking_dispatch_hour"]), or goes out at once if that time has passed.
* Technicians are matched by their service areas (they don't need to be online), skipping anyone with another job
  near that time. Each has REQUEST_NOW["booking_offer_minutes"] to accept. The one who accepts gets a job scheduled
  for the slot; both sides get a reminder REQUEST_NOW["booking_reminder_minutes"] before it.

Rebooking: if the customer asked for a technician they had before, that technician is asked first, alone.

There is no background worker: every poll from the customer's page or a technician's field app calls advance(),
which expires old offers and sends the next round. The monitor command calls advance_all() as a safety net; it also
releases bookings when their time comes and sends the reminders.

Distances use the technician's phone position when it's fresh (they're Available with the field app open), otherwise
their nearest service area. The customer's exact address and phone are only shown to the technician who accepts.
"""
import logging
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Exists, OuterRef
from django.utils import timezone
from django.utils.formats import date_format

from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.phones import filter_phone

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


def distance_to(pro, point, use_live=True):
    """(km, from_live_position) from a technician to a point, or (None, False) if they don't cover it at all."""
    here = _fresh_position(pro) if use_live else None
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
# Booking slots
# ---------------------------------------------------------------------------
def _at(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return timezone.make_aware(datetime.combine(day, time(h, m)))


def booking_days(now=None):
    """[(date, label)] for the days a customer can book, starting today if a slot is still open today."""
    now = timezone.localtime(now or timezone.now())
    out = []
    for i in range(cfg("booking_days") + 1):
        day = now.date() + timedelta(days=i)
        if any(slot_ok(day, n, now) for n in range(len(cfg("booking_slots")))):
            label = date_format(day, "l j M")
            out.append((day, label))
    return out[: cfg("booking_days")]


def slot_bounds(day, index):
    start, end = cfg("booking_slots")[index]
    return _at(day, start), _at(day, end)


def slot_ok(day, index, now=None):
    if not 0 <= index < len(cfg("booking_slots")):
        return False
    start, _ = slot_bounds(day, index)
    now = now or timezone.now()
    return now + timedelta(hours=cfg("booking_min_hours")) <= start <= now + timedelta(days=cfg("booking_days"))


def valid_slot(start, end):
    day = timezone.localtime(start).date()
    return any(slot_bounds(day, n) == (start, end) and slot_ok(day, n) for n in range(len(cfg("booking_slots"))))


def dispatch_time(start, now=None):
    """Bookings go to technicians the evening before (or straight away if that has passed)."""
    now = now or timezone.now()
    day_before = timezone.localtime(start).date() - timedelta(days=1)
    evening = _at(day_before, f"{cfg('booking_dispatch_hour'):02d}:00")
    return max(now, evening)


def slot_text(req):
    if not req.scheduled_for:
        return ""
    s, e = timezone.localtime(req.scheduled_for), timezone.localtime(req.slot_end or req.scheduled_for)
    return f"{date_format(s, 'l j M')}, {s:%H:%M}–{e:%H:%M}"


# ---------------------------------------------------------------------------
# Matching and rounds
# ---------------------------------------------------------------------------
def _eligible(req):
    now = timezone.now()
    busy_with_offer = JobOffer.objects.filter(professional=OuterRef("pk"), status=JobOffer.Status.PENDING, expires_at__gt=now)
    return (Professional.objects.listed()
            .filter(profession__in=req.profession_codes, employee__country=req.town.region.country,
                    employee__user__is_active=True)
            .exclude(offers__request=req)
            .annotate(has_offer=Exists(busy_with_offer)).filter(has_offer=False))


def _can_take(pro, req, radius_km):
    """(km, live) if this technician can be offered the request, else None."""
    from .services import schedule_conflicts
    if req.is_booking:
        if schedule_conflicts(pro, req.scheduled_for):
            return None
        km, live = distance_to(pro, req.point, use_live=False)
        # A booking must be inside the area they cover (their own travel radius), not just within our search radius.
        near = pro.nearest_area(req.point)
        if km is None or km > radius_km or (near and km > near[0].radius_km):
            return None
        return km, live
    if pro.live_status != Professional.Status.AVAILABLE:
        return None
    km, live = distance_to(pro, req.point)
    if km is None or km > radius_km:
        return None
    return km, live


def candidates(req, radius_km):
    """Technicians for the trade within radius_km, nearest first, not already asked and not holding another live offer.
    Requests for now need them Available; bookings need them free at that time."""
    out = []
    for pro in _eligible(req):
        hit = _can_take(pro, req, radius_km)
        if hit:
            out.append((pro, hit[0], hit[1]))
    out.sort(key=lambda x: (x[1], x[0].display_name))
    return out


def _offer_expiry(req):
    if req.is_booking:
        return timezone.now() + timedelta(minutes=cfg("booking_offer_minutes"))
    return timezone.now() + timedelta(seconds=cfg("offer_seconds"))


def _ask(req, found):
    expires = _offer_expiry(req)
    offers = [JobOffer.objects.create(request=req, professional=p, round=max(req.round, 1), expires_at=expires,
                                      distance_km=Decimal(str(round(km, 2))), distance_from_live=live)
              for p, km, live in found]
    for o in offers:
        _alert_technician(o)


def _ask_preferred(req):
    """Rebooking: ask the technician the customer had before, on their own, first."""
    pro = req.preferred_professional
    if not pro or req.offers.filter(professional=pro).exists():
        return False
    if not _eligible(req).filter(pk=pro.pk).exists():
        return False
    hit = _can_take(pro, req, cfg("radii_km")[-1])
    if not hit:
        return False
    _ask(req, [(pro, hit[0], hit[1])])
    return True


def _send_round(req):
    """Ask the next nearest technicians. Moves outwards until someone is found or the rounds run out."""
    if _ask_preferred(req):
        return True
    radii = cfg("radii_km")
    while req.round < len(radii):
        req.round += 1
        found = candidates(req, radii[req.round - 1])[: cfg("per_round")]
        if found:
            req.save(update_fields=["round", "updated_at"])
            _ask(req, found)
            return True
    req.status = JobRequest.Status.NO_TECHNICIAN
    req.closed_at = timezone.now()
    req.save(update_fields=["round", "status", "closed_at", "updated_at"])
    _alert_office_no_technician(req)
    if req.is_booking:
        _alert_customer(req, "We'll call you about your booking",
                        f"No technician has confirmed your visit on {slot_text(req)} yet. Kelhonic's office will call you to arrange it.",
                        sms=True)
    else:
        _alert_customer(req, "We're calling you",
                        "Our technicians nearby are all busy right now. Kelhonic's office will call you shortly.", sms=True)
    return False


def advance(req):
    """Release a booking when its time comes, expire unanswered offers and send the next round if needed.
    Safe to call as often as you like."""
    if req.status not in (JobRequest.Status.SEARCHING, JobRequest.Status.SCHEDULED):
        return req
    with transaction.atomic():
        req = JobRequest.objects.select_for_update().select_related("town__region__country").get(pk=req.pk)
        now = timezone.now()
        if req.status == JobRequest.Status.SCHEDULED:
            if req.dispatch_at and req.dispatch_at > now:
                return req
            req.status = JobRequest.Status.SEARCHING
            req.save(update_fields=["status", "updated_at"])
        if req.status != JobRequest.Status.SEARCHING:
            return req
        req.offers.filter(status=JobOffer.Status.PENDING, expires_at__lte=now).update(
            status=JobOffer.Status.EXPIRED, responded_at=now)
        if not req.offers.filter(status=JobOffer.Status.PENDING).exists():
            if req.is_booking and req.scheduled_for <= now + timedelta(minutes=30):
                # Too close to the visit to keep asking: hand it to the office.
                req.round = len(cfg("radii_km"))
            _send_round(req)
    return req


def send_reminders(now=None):
    """Reminder to technician and customer shortly before a booked visit."""
    now = now or timezone.now()
    soon = now + timedelta(minutes=cfg("booking_reminder_minutes"))
    n = 0
    for req in JobRequest.objects.filter(status=JobRequest.Status.ACCEPTED, scheduled_for__isnull=False,
                                         reminder_sent_at__isnull=True, scheduled_for__lte=soon,
                                         scheduled_for__gt=now - timedelta(hours=2)).select_related("field_job", "accepted_by"):
        job = req.field_job
        if not job or job.status == FieldJob.Status.CANCELLED or job.arrived_at:
            continue
        JobRequest.objects.filter(pk=req.pk).update(reminder_sent_at=now)
        from .services import _tell_technician
        _tell_technician(job, f"Visit soon: {job.reference}",
                         f"{req.customer_name}, {req.location_detail}, {slot_text(req)}. Tap 'On my way' when you leave.")
        _alert_customer(req, "Your technician visits today",
                        f"{req.accepted_by.display_name if req.accepted_by else 'Your technician'} comes {slot_text(req)}. "
                        "You'll see them on the map when they leave.", sms=True)
        n += 1
    return n


def advance_all():
    """Safety net for the scheduled monitor: move along any request nobody is watching, release bookings, remind."""
    n = 0
    now = timezone.now()
    for req in JobRequest.objects.filter(status=JobRequest.Status.SEARCHING):
        advance(req)
        n += 1
    for req in JobRequest.objects.filter(status=JobRequest.Status.SCHEDULED, dispatch_at__lte=now):
        advance(req)
        n += 1
    send_reminders(now)
    return n


# ---------------------------------------------------------------------------
# Customer actions
# ---------------------------------------------------------------------------
def _digits(phone):
    return "".join(c for c in (phone or "") if c.isdigit())[-9:]


@transaction.atomic
def create_request(*, service_type, description, customer_name, customer_phone, lat, lng, location_detail,
                   customer_email="", accuracy=None, ip_address=None, price_guide=None, slot=None,
                   preferred_professional=None, referral_code=""):
    """slot: None for 'now', or (start, end) aware datetimes for a booking."""
    from . import pricing, referrals
    from .services import _point
    lat_d, lng_d, acc = _point(lat, lng, accuracy)
    town = nearest_town((float(lat_d), float(lng_d)))
    if town is None:
        raise ValidationError("Sorry, we don't work in that area yet. Please call us to check.")
    country = town.region.country
    digits = _digits(customer_phone)
    if slot is None:
        if digits and filter_phone(JobRequest.objects.filter(status=JobRequest.Status.SEARCHING, scheduled_for__isnull=True),
                                   "customer_phone", customer_phone).exists():
            raise ValidationError("You already have a request we're working on. Please wait for it, or cancel it first.")
    else:
        if not valid_slot(*slot):
            raise ValidationError("That time is no longer available. Please pick another slot.")
        if digits and filter_phone(JobRequest.objects.filter(status__in=[JobRequest.Status.SCHEDULED, JobRequest.Status.SEARCHING],
                                                             scheduled_for__isnull=False), "customer_phone", customer_phone).count() >= 3:
            raise ValidationError("You already have 3 bookings waiting. Please call us to book more.")
    if price_guide and (price_guide.country_id != country.pk or price_guide.service_type != service_type or not price_guide.is_published):
        price_guide = None
    rule = pricing.rate_at(country, slot[0] if slot else None)
    code = None
    discount = Decimal("0")
    if referral_code:
        code, discount = referrals.check_code(referral_code, customer_phone, country)
    if preferred_professional and not (preferred_professional.is_public and
                                       preferred_professional.employee.country_id == country.pk):
        preferred_professional = None
    req = JobRequest.objects.create(
        service_type=service_type, description=description.strip(), customer_name=customer_name.strip(),
        customer_phone=customer_phone.strip(), customer_email=(customer_email or "").strip().lower(),
        lat=lat_d, lng=lng_d, accuracy_m=acc, location_detail=location_detail.strip(), town=town, ip_address=ip_address,
        price_guide=price_guide, estimate_min=price_guide.min_price if price_guide else None,
        estimate_max=price_guide.max_price if price_guide else None,
        surcharge_label=pricing.rate_label(rule), surcharge_percent=rule.percent if rule else Decimal("0"),
        scheduled_for=slot[0] if slot else None, slot_end=slot[1] if slot else None,
        dispatch_at=dispatch_time(slot[0]) if slot else None,
        status=JobRequest.Status.SCHEDULED if slot else JobRequest.Status.SEARCHING,
        preferred_professional=preferred_professional, referral_code=code, referral_discount=discount)
    log_action(AuditLog.Action.CREATED, obj=req, details={"service": service_type, "town": town.name,
                                                          "booking": slot_text(req) or None})
    if slot:
        _alert_customer(req, "Booking received",
                        f"Your {req.get_service_type_display().lower()} visit on {slot_text(req)} is booked. "
                        "We'll tell you which technician is coming.", sms=True)
        if req.dispatch_at <= timezone.now():
            req.status = JobRequest.Status.SEARCHING
            req.save(update_fields=["status", "updated_at"])
            _send_round(req)
    else:
        _send_round(req)
    return req


@transaction.atomic
def cancel(req, reason=""):
    req = JobRequest.objects.select_for_update().get(pk=req.pk)
    now = timezone.now()
    if req.status in (JobRequest.Status.SEARCHING, JobRequest.Status.SCHEDULED):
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
                                        request__status=JobRequest.Status.SEARCHING).select_related("request__town__region__country"))


def accept(offer, pro, request=None):
    """First to accept wins. Creates the job; for 'now' requests the technician is put on the way."""
    from .services import dispatch_job, note_status, schedule_conflicts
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
        if req.is_booking and schedule_conflicts(pro, req.scheduled_for):
            raise ValidationError("You already have another job at that time.")
        user = pro.employee.user
        note = f"Customer request {req.reference} (Request a technician)."
        if req.is_booking:
            note = f"Customer booking {req.reference} for {slot_text(req)}."
        if req.surcharge_percent:
            note += f" {req.surcharge_label} applies (added automatically to your price)."
        job = dispatch_job(professional=pro, user=user, customer_name=req.customer_name, customer_phone=req.customer_phone,
                           customer_email=req.customer_email, town=req.town, location_detail=req.location_detail,
                           description=req.description, service_type=req.service_type, source="booking",
                           scheduled_for=req.scheduled_for, office_note=note, request=request)
        job.site_lat, job.site_lng = req.lat, req.lng
        fields = ["site_lat", "site_lng", "updated_at"]
        if not req.is_booking:
            job.en_route_at = now
            fields.append("en_route_at")
            if _fresh_position(pro):
                job.live_lat, job.live_lng, job.live_updated_at = pro.last_lat, pro.last_lng, now
                fields += ["live_lat", "live_lng", "live_updated_at"]
        job.save(update_fields=fields)
        note_status(job, user, f"Accepted the booking for {slot_text(req)}." if req.is_booking
                    else "Accepted the customer's request and is on the way.")
        offer.status, offer.responded_at = JobOffer.Status.ACCEPTED, now
        offer.save(update_fields=["status", "responded_at"])
        req.offers.filter(status=JobOffer.Status.PENDING).exclude(pk=offer.pk).update(
            status=JobOffer.Status.WITHDRAWN, responded_at=now)
        req.status, req.accepted_by, req.accepted_at, req.field_job = JobRequest.Status.ACCEPTED, pro, now, job
        req.save(update_fields=["status", "accepted_by", "accepted_at", "field_job", "updated_at"])
        if not req.is_booking:
            pro.set_status(Professional.Status.BUSY)
        log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=req,
                   details={"to": "accepted", "technician": pro.display_name, "job": job.reference})
        if req.is_booking:
            _alert_customer(req, f"{pro.display_name} will visit {slot_text(req)}",
                            f"Your booking is confirmed with {pro.display_name}. We'll remind you before the visit.", sms=True)
        else:
            _alert_customer(req, f"{pro.display_name} is on the way",
                            f"Your {req.get_service_type_display().lower()} technician accepted. Tap to follow them on the map.",
                            sms=True)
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
# Hooks from the live tracking (services.live_update / check_in / on_my_way)
# ---------------------------------------------------------------------------
def on_my_way(job):
    """A booked technician tapped 'On my way': tell the customer."""
    req = getattr(job, "job_request", None)
    if req and req.is_booking:
        _alert_customer(req, f"{job.professional.display_name} is on the way",
                        "Your technician has left for your booking. Tap to follow them on the map.", sms=True)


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
    if req.is_booking:
        title = f"Booking: {req.get_service_type_display().lower()} {slot_text(req)}, {offer.distance_km:.1f} km"
        body = f"{req.town.name}: {req.description[:120]}. Accept within {cfg('booking_offer_minutes')} minutes."
        ttl = cfg("booking_offer_minutes") * 60
    else:
        title = f"New {req.get_service_type_display().lower()} request, {offer.distance_km:.1f} km away"
        body = f"{req.town.name}: {req.description[:120]}. Accept within {cfg('offer_seconds')} seconds."
        ttl = cfg("offer_seconds")
    if req.preferred_professional_id == pro.pk:
        title = "A previous customer asked for you: " + title
    transaction.on_commit(lambda: notify_users(
        [user], category=Notification.Category.PROJECT, title=title, message=body, link="/dashboard/field/",
        push_tag="kp-offer", urgent=True, ttl=ttl))


def _alert_office_no_technician(req):
    from apps.accounts.models import Role
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    what = f"booking for {slot_text(req)}" if req.is_booking else "request"
    transaction.on_commit(lambda: notify_roles(
        [Role.OPERATIONS_MANAGER, Role.MANAGING_DIRECTOR],
        category=Notification.Category.CALLBACK, title=f"Call this customer: no technician took the {what} ({req.reference})",
        message=f"{req.customer_name} {req.customer_phone} needs {req.get_service_type_display().lower()} help near "
                f"{req.town.name}. No technician accepted.",
        link=f"/dashboard/network/requests/{req.public_id}/"))


def _alert_customer(req, title, body, sms=False):
    """Phone alert (if the customer allowed it), email (if they gave one) and, for the key moments, a text message."""
    url = req.get_absolute_url()
    site = settings.SITE_URL.rstrip("/")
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
        email, ctx = req.customer_email, {"title": title, "message": body, "link": site + url, "req": req}
        transaction.on_commit(lambda: send_templated_email(f"{title} — {req.reference}", "emails/job_request_update.html", ctx, email))
    if sms:
        from apps.notifications.sms import send_sms_later
        send_sms_later(req.customer_phone, f"Kelhonic: {title}. {body} {site}{url}", purpose=title[:40],
                       country_code=req.town.region.country.code)
