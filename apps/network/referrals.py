"""
Refer a friend.

* Every client can get a code in the client portal and share it (WhatsApp link to the request form with ?ref=CODE).
* A new customer who uses a code gets REFERRAL_AMOUNTS[country] off their first job.
* Once that first job's invoice is fully paid, the friend who referred them gets the same amount as a credit
  (CustomerCredit) that comes off their next job automatically.
* Both discounts are paid for by Kelhonic: they're kept in FieldJob.promo_discount so the technician's payout
  is worked out as if they weren't there.
"""
import secrets
from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from .models import CustomerCredit, FieldJob, JobRequest, ReferralCode

ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"   # no 0/O or 1/I to avoid mix-ups


def amount_for(country):
    return Decimal(str(settings.REFERRAL_AMOUNTS.get(country.code, 0)))


def code_for(client):
    """The client's referral code (created the first time)."""
    rc = ReferralCode.objects.filter(client=client).first()
    if rc:
        return rc
    for _ in range(20):
        code = "KP" + "".join(secrets.choice(ALPHABET) for _ in range(6))
        if not ReferralCode.objects.filter(code=code).exists():
            return ReferralCode.objects.create(client=client, code=code)
    raise RuntimeError("Could not make a referral code")


def _digits(phone):
    return "".join(c for c in (phone or "") if c.isdigit())[-9:]


def is_new_customer(phone):
    """Nobody with this phone number has had a job with us yet."""
    from apps.clients.models import Client
    from apps.core.phones import filter_phone
    if len(_digits(phone)) < 7:
        return False
    if filter_phone(FieldJob.objects.exclude(status__in=["cancelled", "rejected"]), "customer_phone", phone).exists():
        return False
    for c in filter_phone(Client.objects.all(), "phone", phone):
        if c.invoices.exists() or c.field_jobs.exists():
            return False
    return True


def check_code(code, phone, country):
    """(ReferralCode, discount) or ValidationError with a message the customer understands."""
    code = (code or "").strip().upper().replace(" ", "")
    rc = ReferralCode.objects.select_related("client__country").filter(code=code).first()
    if not rc or rc.client.is_archived:
        raise ValidationError("That referral code isn't valid. Check it, or leave the box empty.")
    if _digits(rc.client.phone) == _digits(phone):
        raise ValidationError("You can't use your own referral code. Share it with friends instead.")
    if rc.client.country_id != country.pk:
        raise ValidationError("That referral code is for another country.")
    if not is_new_customer(phone):
        raise ValidationError("Referral codes are for first-time customers. You're already a Kelhonic customer — welcome back!")
    from apps.core.phones import filter_phone
    if filter_phone(JobRequest.objects.filter(referral_code__isnull=False).exclude(status=JobRequest.Status.CANCELLED),
                    "customer_phone", phone).exists():
        raise ValidationError("A referral code has already been used for this phone number.")
    return rc, amount_for(country)


def credit_balance(client, currency=None):
    qs = CustomerCredit.objects.filter(client=client, used_at__isnull=True)
    if currency:
        qs = qs.filter(currency=currency)
    return sum((c.amount for c in qs), Decimal("0"))


@transaction.atomic
def discount_for_job(job, client, subtotal):
    """Called when the office approves a job: the referral welcome discount plus any credit the client has,
    up to the job's subtotal. Marks the credits as used. Returns (amount, description)."""
    parts, total = [], Decimal("0")
    req = getattr(job, "job_request", None)
    if req and req.referral_discount and req.referral_code_id:
        total += req.referral_discount
        parts.append(f"referral welcome discount {req.referral_discount:,.0f}")
    currency = job.town.region.country.currency
    for c in CustomerCredit.objects.select_for_update().filter(client=client, used_at__isnull=True, currency=currency):
        if total >= subtotal:
            break
        total += c.amount
        c.used_on, c.used_at = job, timezone.now()
        c.save(update_fields=["used_on", "used_at", "updated_at"])
        parts.append(f"credit {c.amount:,.0f} ({c.reason})")
    total = min(total, subtotal)
    return total, "; ".join(parts)


def reward_referrer(job):
    """The referred customer's first job is paid: give the friend who referred them their credit (once)."""
    req = getattr(job, "job_request", None)
    if not req or not req.referral_code_id or req.referral_rewarded_at:
        return None
    with transaction.atomic():
        req = JobRequest.objects.select_for_update().select_related("referral_code__client").get(pk=req.pk)
        if req.referral_rewarded_at:
            return None
        referrer = req.referral_code.client
        amount = amount_for(referrer.country)
        if amount <= 0:
            return None
        credit = CustomerCredit.objects.create(client=referrer, currency=referrer.country.currency, amount=amount,
                                               reason=f"Thank you for referring {req.customer_name.split(' ')[0]}",
                                               source_request=req)
        req.referral_rewarded_at = timezone.now()
        req.save(update_fields=["referral_rewarded_at", "updated_at"])
    from apps.notifications.sms import send_sms_later
    send_sms_later(referrer.phone, f"Kelhonic: thank you! {req.customer_name.split(' ')[0]} used your referral code. "
                                   f"{referrer.country.currency.symbol} {amount:,.0f} comes off your next job.",
                   purpose="referral reward", country_code=referrer.country.code)
    return credit
