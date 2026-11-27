"""Email opt-outs and data-subject requests.

Unsubscribe: every non-essential email (review and Google review requests) carries a one-click link and the
List-Unsubscribe headers mail apps use for their own "Unsubscribe" button.

Data requests: anyone can ask to see, correct or delete their data, or object to how it's used. They confirm
their email first (stops someone asking about another person's data), then the office has a deadline
(settings.DATA_REQUEST_DAYS, from the Kenya Data Protection (General) Regulations 2021). Staff can find
everything held for that email/phone, download it, and anonymise what the law doesn't require us to keep.
"""
import json
from datetime import timedelta

from django.conf import settings
from django.core import signing
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from .models import DataRequest, EmailOptOut

UNSUB_SALT = "email-unsubscribe"
VERIFY_SALT = "data-request-verify"


# ------------------------------------------------------------------------------------------- unsubscribe
def unsubscribe_url(email):
    token = signing.dumps(email.strip().lower(), salt=UNSUB_SALT)
    return settings.SITE_URL.rstrip("/") + reverse("privacy:unsubscribe", args=[token])


def email_from_token(token):
    try:
        return signing.loads(token, salt=UNSUB_SALT)   # no expiry: unsubscribe links must always work
    except signing.BadSignature:
        return None


def opted_out(email):
    return bool(email) and EmailOptOut.objects.filter(email=email.strip().lower()).exists()


def opt_out(email, source="link"):
    EmailOptOut.objects.get_or_create(email=email.strip().lower(), defaults={"source": source})


def list_unsubscribe_headers(email):
    """Headers that give mail apps (Gmail, Outlook…) their own one-click Unsubscribe button (RFC 8058)."""
    return {"List-Unsubscribe": f"<{unsubscribe_url(email)}>", "List-Unsubscribe-Post": "List-Unsubscribe=One-Click"}


# ------------------------------------------------------------------------------------------- data requests
def _reference():
    from apps.core.utils import generate_reference
    return generate_reference(DataRequest, "DR", field="reference")


@transaction.atomic
def create_request(*, kind, full_name, email, phone="", details="", request=None):
    from apps.core.utils import get_client_ip, send_templated_email
    dr = DataRequest.objects.create(reference=_reference(), kind=kind, full_name=full_name.strip(), email=email.strip().lower(),
                                    phone=phone.strip(), details=details.strip(),
                                    ip_address=(get_client_ip(request) or None) if request else None)
    token = signing.dumps(str(dr.public_id), salt=VERIFY_SALT)
    link = settings.SITE_URL.rstrip("/") + reverse("privacy:request_verify", args=[token])
    transaction.on_commit(lambda: send_templated_email(
        f"Confirm your data request {dr.reference}", "emails/data_request_verify.html", {"dr": dr, "verify_url": link}, dr.email))
    return dr


def verify(token):
    """Confirm the email address. Starts the legal deadline. Returns the request or None."""
    try:
        public_id = signing.loads(token, salt=VERIFY_SALT, max_age=60 * 60 * 72)
    except signing.BadSignature:
        return None
    dr = DataRequest.objects.filter(public_id=public_id).first()
    if dr and dr.status == DataRequest.Status.UNVERIFIED:
        days = settings.DATA_REQUEST_DAYS.get(dr.kind, 14)
        dr.status, dr.verified_at = DataRequest.Status.OPEN, timezone.now()
        dr.due_on = timezone.localdate() + timedelta(days=days)
        dr.save(update_fields=["status", "verified_at", "due_on", "updated_at"])
        _alert_staff(dr)
    return dr


def _alert_staff(dr):
    from apps.accounts.models import Role
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    notify_roles([Role.SUPER_ADMIN, Role.MANAGING_DIRECTOR], category=Notification.Category.SYSTEM,
                 title=f"Data request {dr.reference}: {dr.get_kind_display().lower()}",
                 message=f"{dr.full_name} ({dr.email}). Answer by {dr.due_on:%d %b %Y}.",
                 link=reverse("privacy_dash:detail", args=[dr.public_id]))


def close(dr, user, *, status, outcome):
    from apps.core.utils import send_templated_email
    dr.status, dr.outcome, dr.handled_by, dr.completed_at = status, outcome, user, timezone.now()
    dr.save(update_fields=["status", "outcome", "handled_by", "completed_at", "updated_at"])
    send_templated_email(f"Your data request {dr.reference}", "emails/data_request_closed.html", {"dr": dr}, dr.email)


# ------------------------------------------------------------------------------------------- find / export / anonymise
def _sources():
    """(label, model path, email field, phone field, name fields, anonymisable?, why kept)"""
    return [
        ("Quote requests", "enquiries.Enquiry", "email", "phone", ["full_name"], True, ""),
        ("Call-back requests", "callcenter.CallbackRequest", "email", "phone", ["full_name"], True, ""),
        ("Contact messages", "website.ContactMessage", "email", "phone", ["full_name"], True, ""),
        ("Job applications", "careers.JobApplication", "email", "phone", ["full_name"], True, ""),
        ("Maintenance plan requests", "care.PlanSubscription", "email", "phone", ["customer_name"], False,
         "Linked to invoices, which tax law requires us to keep."),
        ("Technician jobs", "network.FieldJob", "customer_email", "customer_phone", ["customer_name"], False,
         "Linked to invoices and technician payouts, which tax law requires us to keep."),
        ("Payment-request reports", "network.PaymentReport", None, "reporter_phone", ["reporter_name"], True, ""),
        ("Warranty claims", "care.WarrantyClaim", None, "phone", ["customer_name"], True, ""),
        ("Client records", "clients.Client", "email", "phone", ["name"], False,
         "Invoices, receipts and quotations are tax records and must be kept."),
    ]


def _phone_tail(phone):
    digits = "".join(c for c in phone or "" if c.isdigit())
    return digits[-9:] if len(digits) >= 9 else ""


def find(email, phone=""):
    """Everything held for this email/phone: [(label, model, queryset, anonymisable, why_kept)]."""
    from django.apps import apps
    from django.db.models import Q
    email = (email or "").strip().lower()
    tail = _phone_tail(phone)
    out = []
    for label, path, ef, pf, _names, can, why in _sources():
        model = apps.get_model(path)
        q = Q()
        if ef and email:
            q |= Q(**{f"{ef}__iexact": email})
        if pf and tail:
            q |= Q(**{f"{pf}__endswith": tail})
        if not q:
            continue
        qs = model.objects.filter(q)
        if qs.exists():
            out.append((label, model, qs, can, why))
    from django.contrib.auth import get_user_model
    users = get_user_model().objects.filter(email__iexact=email, user_type="client") if email else None
    if users is not None and users.exists():
        out.append(("Client portal account", get_user_model(), users, True, ""))
    from .models import EmailOptOut
    return out


def export(email, phone=""):
    """A JSON copy of everything found, for an access request."""
    from django.core.serializers.json import DjangoJSONEncoder
    data = {"generated": timezone.now().isoformat(), "email": email, "phone": phone, "records": {}}
    skip = {"password", "ip_address", "id"}
    for label, model, qs, _can, _why in find(email, phone):
        rows = []
        for obj in qs:
            row = {f.name: getattr(obj, f.attname) for f in obj._meta.concrete_fields if f.name not in skip}
            rows.append({k: (str(v) if hasattr(v, "url") else v) for k, v in row.items()})
        data["records"][label] = rows
    return json.dumps(data, cls=DjangoJSONEncoder, indent=2, ensure_ascii=False)


@transaction.atomic
def anonymise(email, phone="", user=None):
    """Remove personal details from records we don't have to keep. Returns (done, kept) summaries."""
    from django.apps import apps
    done, kept = [], []
    for label, model, qs, can, why in find(email, phone):
        n = qs.count()
        if not can:
            kept.append(f"{label}: {n} kept. {why}")
            continue
        if model is apps.get_model(settings.AUTH_USER_MODEL):
            for u in qs:
                u.is_active = False
                u.email = f"deleted-{u.pk}@invalid.local"
                u.first_name, u.last_name = "Deleted", "user"
                u.set_unusable_password()
                u.save()
            done.append(f"{label}: {n} closed and anonymised")
            continue
        source = next(s for s in _sources() if s[1].split(".")[1] == model.__name__)
        _label, _path, ef, pf, names, _c, _w = source
        updates = {nf: "Deleted on request" for nf in names}
        if ef:
            updates[ef] = ""
        if pf:
            updates[pf] = ""
        if "ip_address" in [f.name for f in model._meta.concrete_fields]:
            updates["ip_address"] = None
        qs.update(**updates)
        done.append(f"{label}: {n} anonymised")
    if email:
        opt_out(email, source="staff")   # never email them again about reviews
    from apps.audit.models import AuditLog
    from apps.audit.services import log_action
    log_action(AuditLog.Action.UPDATED, user=user, details={"privacy": "anonymised", "done": done, "kept": kept})
    return done, kept
