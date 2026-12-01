"""
Customers sign in to the client portal with their phone number and a 6-digit code.

* The code goes by SMS when SMS is switched on; otherwise to the email address on their past requests or jobs.
* A code lasts 10 minutes, works once, and allows 5 wrong tries. At most 3 codes per number per hour.
* On success the customer's client record is found by phone number (or made from their latest request), a portal
  login is linked to it if they don't have one, and they're signed in. They then see all their jobs, receipts and
  warranties, and can book the same technician again.
"""
import hashlib
import hmac
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.core.phones import filter_phone
from apps.network.models import FieldJob, JobRequest, PhoneLoginCode

User = get_user_model()
CODE_MINUTES = 10
MAX_TRIES = 5
MAX_CODES_PER_HOUR = 3


def international(phone):
    """'0712 345 678' -> '254712345678'. Kenya is assumed for local numbers starting with 0; Nigeria needs +234."""
    d = "".join(c for c in (phone or "") if c.isdigit())
    if d.startswith("0") and len(d) == 10:
        d = "254" + d[1:]
    elif len(d) == 9 and d[0] in "17":
        d = "254" + d
    if not 11 <= len(d) <= 15:
        raise ValidationError("Enter your phone number, e.g. 0712 345 678 (or +234… in Nigeria).")
    return d


def _hash(phone, code):
    return hmac.new(settings.SECRET_KEY.encode(), f"{phone}:{code}".encode(), hashlib.sha256).hexdigest()


def _tail(phone):
    return phone[-9:]


def _email_for(phone):
    from apps.clients.models import Client
    for qs in (filter_phone(JobRequest.objects.exclude(customer_email=""), "customer_phone", phone),
               filter_phone(FieldJob.objects.exclude(customer_email=""), "customer_phone", phone)):
        hit = qs.order_by("-created_at").values_list("customer_email", flat=True).first()
        if hit:
            return hit
    c = filter_phone(Client.objects.filter(is_archived=False).exclude(email=""), "phone", phone).first()
    return c.email if c else ""


def mask_email(e):
    name, _, domain = e.partition("@")
    return (name[:2] + "•••@" + domain) if domain else "your email"


def request_code(phone, ip=None):
    """Send a code. Returns ('sms'|'email', where) — or ('none', '') when there's no way to reach this number."""
    from apps.notifications.sms import send_sms, sms_enabled
    phone = international(phone)
    recent = PhoneLoginCode.objects.filter(phone=phone, created_at__gte=timezone.now() - timedelta(hours=1)).count()
    if recent >= MAX_CODES_PER_HOUR:
        raise ValidationError("Too many codes for this number. Please wait an hour, or call us.")
    code = f"{secrets.randbelow(1_000_000):06d}"
    text = f"Your Kelhonic sign-in code is {code}. It expires in {CODE_MINUTES} minutes. Never share it with anyone."
    via, where = "none", ""
    if sms_enabled():
        country = "NG" if phone.startswith("234") else "KE"
        if send_sms("+" + phone, text, purpose="sign-in code", country_code=country) == "sent":
            via, where = "sms", "•••" + phone[-3:]
    if via == "none":
        email = _email_for(phone)
        if email:
            from apps.core.utils import send_templated_email
            send_templated_email("Your Kelhonic sign-in code", "emails/phone_login_code.html",
                                 {"code": code, "minutes": CODE_MINUTES}, email)
            via, where = "email", mask_email(email)
    if via != "none":
        PhoneLoginCode.objects.create(phone=phone, code_hash=_hash(phone, code), sent_via=via, ip_address=ip,
                                      expires_at=timezone.now() + timedelta(minutes=CODE_MINUTES))
    return via, where


def verify(phone, code):
    """Returns the portal user for this phone, creating the client record and login if needed.
    A wrong guess is counted even though the call fails, so the 5-try limit can't be dodged."""
    phone = international(phone)
    code = "".join(c for c in (code or "") if c.isdigit())
    with transaction.atomic():
        rec = (PhoneLoginCode.objects.select_for_update()
               .filter(phone=phone, used_at__isnull=True, expires_at__gt=timezone.now()).order_by("-created_at").first())
        if rec is None:
            problem = "That code has expired. Ask for a new one."
        elif rec.attempts >= MAX_TRIES:
            problem = "Too many wrong codes. Ask for a new one."
        elif not hmac.compare_digest(rec.code_hash, _hash(phone, code)):
            rec.attempts += 1
            rec.save(update_fields=["attempts"])
            problem = "That code isn't right. Check it and try again."
        else:
            rec.used_at = timezone.now()
            rec.save(update_fields=["used_at"])
            problem = ""
    if problem:
        raise ValidationError(problem)
    with transaction.atomic():
        client = client_for_phone(phone)
        return portal_user_for(client, phone)


def client_for_phone(phone):
    from apps.clients.models import Client
    from apps.core.models import CountryConfiguration
    existing = filter_phone(Client.objects.filter(is_archived=False), "phone", phone).order_by("-created_at").first()
    if existing:
        return existing
    latest = (filter_phone(JobRequest.objects.all(), "customer_phone", phone).select_related("town__region__country").order_by("-created_at").first()
              or filter_phone(FieldJob.objects.all(), "customer_phone", phone).select_related("town__region__country").order_by("-created_at").first())
    country = latest.town.region.country if latest else CountryConfiguration.objects.filter(
        code="NG" if phone.startswith("234") else "KE").first()
    email = (latest.customer_email if latest else "") or ""
    if email and Client.objects.filter(email__iexact=email, is_archived=False).exists():
        email = ""   # another client already uses it
    return Client.objects.create(
        name=(latest.customer_name if latest else "") or "Customer", phone="+" + phone, email=email, country=country,
        city=latest.town.name if latest else "", physical_address=latest.location_detail if latest else "",
        notes="Created when the customer signed in with their phone number.")


def portal_user_for(client, phone):
    if client.portal_user_id:
        user = client.portal_user
        if not user.is_active:
            raise ValidationError("Your portal access is switched off. Please contact us.")
        return user
    email = client.email if client.email and not User.objects.filter(email__iexact=client.email).exists() \
        else f"phone-{phone}@phone.kelhonic.invalid"   # placeholder: never emailed (.invalid can't be delivered)
    user = User(username=f"phone-{phone}", email=email, first_name=client.name.split(" ")[0][:150],
                user_type=User.UserType.CLIENT)
    user.set_unusable_password()
    user.save()
    client.portal_user = user
    client.save(update_fields=["portal_user", "updated_at"])
    return user
