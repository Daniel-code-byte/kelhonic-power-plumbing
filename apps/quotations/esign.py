"""Online quotation signing (electronic acceptance).

A client accepts a sent quotation by typing their full name, optionally drawing a signature, and
confirming they agree to the terms. We keep a SHA-256 fingerprint of the exact content they saw, plus
time, IP address and browser, and email them a signed PDF copy.
"""
import base64
import binascii
import hashlib
import json

from django.conf import settings
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.core.utils import get_client_ip

from .models import Quotation, QuotationSignature

SALT = "quote-sign"
MAX_PNG_BYTES = 200 * 1024


def document_hash(q):
    """Fingerprint of everything the client agrees to. Any change to the content changes the hash."""
    data = {
        "number": q.number, "revision": q.revision, "client": q.client_id, "currency": q.currency.code,
        "issue": q.issue_date.isoformat(), "expiry": q.expiry_date.isoformat(),
        "title": q.project_title, "location": q.project_location, "scope": q.service_description,
        "items": [[i.description, str(i.quantity), i.unit, str(i.unit_price)] for i in q.items.all().order_by("order", "id")],
        "discount": str(q.discount), "tax_rate": str(q.tax_rate), "subtotal": str(q.subtotal),
        "tax": str(q.tax_amount), "total": str(q.grand_total),
        "payment_terms": q.payment_terms, "terms": q.terms_and_conditions,
    }
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def clean_signature_png(data_url):
    """Decode a drawn signature (PNG data URL from the signature pad). Empty is allowed (typed name signs)."""
    data_url = (data_url or "").strip()
    if not data_url:
        return None
    prefix = "data:image/png;base64,"
    if not data_url.startswith(prefix):
        raise ValidationError("The drawn signature could not be read. Clear it and try again.")
    try:
        raw = base64.b64decode(data_url[len(prefix):], validate=True)
    except (binascii.Error, ValueError):
        raise ValidationError("The drawn signature could not be read. Clear it and try again.")
    if len(raw) > MAX_PNG_BYTES or not raw.startswith(b"\x89PNG\r\n\x1a\n"):
        raise ValidationError("The drawn signature could not be read. Clear it and try again.")
    return raw


def token_for(q):
    return signing.dumps(str(q.public_id), salt=SALT)


def sign_url(q):
    return settings.SITE_URL.rstrip("/") + reverse("quote_sign", args=[token_for(q)])


def quotation_from_token(token):
    """The quotation for a signing link, or None. Links stop working 30 days after the quote expires."""
    try:
        public_id = signing.loads(token, salt=SALT, max_age=60 * 60 * 24 * 365)
    except signing.BadSignature:
        return None
    q = Quotation.objects.select_related("client", "currency", "country").filter(public_id=public_id, is_archived=False).first()
    if q and q.expiry_date < timezone.localdate() - timezone.timedelta(days=30):
        return None
    return q


def signature_b64(sig):
    return base64.b64encode(bytes(sig.signature_png)).decode() if sig and sig.signature_png else ""


def record_context(q):
    """Template context for showing the latest signature of a quotation."""
    sig = q.signatures.order_by("-signed_at").first()
    return {"sig": sig, "intact": is_intact(sig) if sig else False, "sig_b64": signature_b64(sig)}


def current_signature(q):
    return q.signatures.filter(revision=q.revision).first()


def is_intact(sig):
    """True while the quotation still matches what was signed."""
    return sig is not None and sig.revision == sig.quotation.revision and sig.document_hash == document_hash(sig.quotation)


@transaction.atomic
def sign(q, *, name, title="", email="", png=None, agreed=False, request=None, user=None, method=QuotationSignature.Method.PORTAL):
    from . import services as q_svc
    q = Quotation.objects.select_for_update().get(pk=q.pk)
    if not agreed:
        raise ValidationError("Tick the box to confirm you accept the quotation and its terms.")
    name = " ".join((name or "").split())
    if len(name) < 3 or " " not in name:
        raise ValidationError("Type your full name (first and last name) to sign.")
    if q.status != Quotation.Status.SENT:
        raise ValidationError("This quotation is not waiting for a signature.")
    digest = document_hash(q)
    q_svc.client_respond(q, True, user, request)   # checks expiry; records acceptance, audit log and staff alerts
    sig = QuotationSignature.objects.create(
        quotation=q, revision=q.revision, signer_name=name, signer_title=(title or "")[:120], signer_email=email or "",
        signature_png=png, agreed_terms=True, document_hash=digest, method=method, user=user,
        ip_address=get_client_ip(request) or None if request else None,
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:300] if request else ""),
    )
    from apps.audit.models import AuditLog
    from apps.audit.services import log_action
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=q,
               details={"signed_by": name, "method": method, "revision": q.revision, "hash": digest})
    transaction.on_commit(lambda: send_signed_copy(sig.pk))
    return sig


def send_signed_copy(sig_pk):
    from apps.core.utils import send_templated_email
    from apps.reports.pdf import filename, quotation_pdf
    sig = QuotationSignature.objects.select_related("quotation__client", "quotation__currency").get(pk=sig_pk)
    q = sig.quotation
    to = sorted({e for e in (q.client.email, sig.signer_email) if e})
    if to:
        send_templated_email(
            f"Signed quotation {q.number}", "emails/quotation_signed.html", {"quotation": q, "sig": sig}, to,
            attachments=[(filename("Quotation", q.number + "-signed"), quotation_pdf(q), "application/pdf")],
        )
