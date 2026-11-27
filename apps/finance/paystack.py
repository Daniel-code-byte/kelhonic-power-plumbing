"""
Paystack integration (https://paystack.com/docs/api/).

Flow:
  1. initialize_for_invoice() — server creates the transaction with the
     invoice's outstanding balance and currency. The client is redirected to
     Paystack's hosted checkout. Amounts are NEVER taken from the browser.
  2. Paystack redirects back to our callback; we call verify() server-side.
  3. Paystack also POSTs a webhook signed with HMAC-SHA512 of the raw body
     using the secret key; we verify the signature before trusting it.
  4. process_verified() is idempotent: only a verified, successful charge
     with matching amount AND currency records a Payment, exactly once.

Keys are read from settings (environment variables) only.
"""
import hashlib
import hmac
import logging
import secrets
from decimal import Decimal

import requests
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured, ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from apps.accounts.models import Role
from apps.core.money import q2
from apps.invoices.models import Invoice
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles

from .models import Payment, PaymentMethod, PaystackTransaction
from .services import record_payment

logger = logging.getLogger(__name__)
TIMEOUT = 20


class PaystackError(Exception):
    pass


def is_configured():
    return bool(settings.PAYSTACK_SECRET_KEY and settings.PAYSTACK_PUBLIC_KEY)


def _headers():
    if not settings.PAYSTACK_SECRET_KEY:
        raise ImproperlyConfigured("PAYSTACK_SECRET_KEY is not set.")
    return {"Authorization": f"Bearer {settings.PAYSTACK_SECRET_KEY}", "Content-Type": "application/json"}


def to_subunit(amount: Decimal) -> int:
    """KES and NGN are both sent to Paystack in the smallest unit (x100)."""
    return int((q2(amount) * 100).to_integral_value())


def _api(method, path, **kwargs):
    url = settings.PAYSTACK_API_URL.rstrip("/") + path
    try:
        resp = requests.request(method, url, headers=_headers(), timeout=TIMEOUT, **kwargs)
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        logger.exception("Paystack request failed: %s %s", method, path)
        raise PaystackError("The payment service could not be reached. Please try again.") from exc
    if not resp.ok or not data.get("status"):
        logger.warning("Paystack error on %s: %s", path, data.get("message"))
        raise PaystackError(data.get("message") or "The payment could not be started.")
    return data["data"]


def new_reference(invoice):
    return f"KPP-{invoice.number[-12:]}-{secrets.token_hex(5).upper()}"


@transaction.atomic
def initialize_for_invoice(invoice, email, receipt=None):
    """
    Start a hosted checkout for the full outstanding balance. `receipt` holds the
    receipt details collected before payment (name, phone, organisation, tax_pin).
    Returns the authorization URL.
    """
    receipt = receipt or {}
    invoice = Invoice.objects.select_for_update().select_related("currency", "client").get(pk=invoice.pk)
    if invoice.status in (Invoice.Status.DRAFT, Invoice.Status.CANCELLED, Invoice.Status.PAID):
        raise ValidationError("This invoice is not open for payment.")
    if invoice.currency.code not in settings.PAYSTACK_CURRENCIES:
        raise ValidationError(f"Online payment is not available for {invoice.currency.code}.")
    amount = invoice.outstanding
    if amount <= 0:
        raise ValidationError("Nothing is outstanding on this invoice.")

    reference = new_reference(invoice)
    callback = settings.SITE_URL.rstrip("/") + reverse("portal:paystack_callback")
    data = _api("POST", "/transaction/initialize", json={
        "email": email, "amount": to_subunit(amount), "currency": invoice.currency.code,
        "reference": reference, "callback_url": callback,
        "metadata": {"invoice_number": invoice.number, "invoice_id": str(invoice.public_id), "receipt_name": receipt.get("name", ""),
                     "client_number": invoice.client.client_number,
                     "custom_fields": [{"display_name": "Invoice", "variable_name": "invoice", "value": invoice.number}]},
    })
    PaystackTransaction.objects.create(
        reference=reference, invoice=invoice, client=invoice.client, amount=amount,
        currency=invoice.currency.code, email=email, authorization_url=data.get("authorization_url", ""),
        receipt_name=(receipt.get("name") or "")[:150], receipt_phone=(receipt.get("phone") or "")[:30],
        receipt_organisation=(receipt.get("organisation") or "")[:200], receipt_tax_pin=(receipt.get("tax_pin") or "")[:40],
    )
    return data["authorization_url"]


def verify(reference):
    return _api("GET", f"/transaction/verify/{reference}")


def valid_signature(raw_body: bytes, signature: str) -> bool:
    if not settings.PAYSTACK_SECRET_KEY or not signature:
        return False
    expected = hmac.new(settings.PAYSTACK_SECRET_KEY.encode(), raw_body, hashlib.sha512).hexdigest()
    return hmac.compare_digest(expected, signature)


@transaction.atomic
def process_verified(data):
    """
    Apply a verified Paystack transaction payload. Safe to call repeatedly
    (callback and webhook may both arrive). Returns the PaystackTransaction.
    """
    reference = data.get("reference", "")
    try:
        txn = PaystackTransaction.objects.select_for_update().select_related("invoice__currency").get(reference=reference)
    except PaystackTransaction.DoesNotExist:
        logger.warning("Paystack reference %s not found", reference)
        return None
    if txn.status == PaystackTransaction.Status.SUCCESS:
        return txn  # already processed — idempotent

    txn.raw_verification = data
    txn.gateway_response = (data.get("gateway_response") or "")[:200]
    txn.channel = (data.get("channel") or "")[:40]
    status = data.get("status")
    if status != "success":
        txn.status = PaystackTransaction.Status.ABANDONED if status == "abandoned" else PaystackTransaction.Status.FAILED
        txn.save()
        return txn

    expected = to_subunit(txn.amount)
    if int(data.get("amount", -1)) != expected or (data.get("currency") or "").upper() != txn.currency:
        txn.status = PaystackTransaction.Status.MISMATCH
        txn.save()
        notify_roles([Role.FINANCE], category=Notification.Category.PAYMENT,
                     title=f"Paystack amount mismatch on {txn.invoice.number}",
                     message=f"Reference {reference}: expected {txn.currency} {txn.amount}, received {data.get('currency')} "
                             f"{Decimal(int(data.get('amount', 0))) / 100}. Review before recording.", email=True)
        return txn

    try:
        payment = record_payment(
            invoice=txn.invoice, amount=txn.amount, method=PaymentMethod.PAYSTACK, user=None,
            payment_date=timezone.localdate(), transaction_reference=reference,
            notes=f"Paid online via Paystack ({txn.channel or 'checkout'}).",
            channel=Payment.Channel.GATEWAY, gateway_name="paystack", gateway_status="success",
            gateway_payload={"id": data.get("id"), "channel": data.get("channel"), "paid_at": data.get("paid_at"),
                             "authorization": {k: (data.get("authorization") or {}).get(k) for k in
                                               ("last4", "brand", "card_type", "bank", "mobile_money_number")},
                             "gateway_response": data.get("gateway_response")},
            payer={"name": txn.receipt_name, "email": txn.email, "phone": txn.receipt_phone,
                   "organisation": txn.receipt_organisation, "tax_pin": txn.receipt_tax_pin},
        )
    except ValidationError as exc:
        # e.g. invoice was settled another way while the client was at checkout
        txn.status = PaystackTransaction.Status.MISMATCH
        txn.gateway_response = str(exc)[:200]
        txn.save()
        notify_roles([Role.FINANCE], category=Notification.Category.PAYMENT,
                     title=f"Paystack payment needs review: {txn.invoice.number}",
                     message=f"Reference {reference} succeeded but could not be applied: {exc}. A refund or credit may be needed.",
                     email=True)
        return txn

    txn.status = PaystackTransaction.Status.SUCCESS
    txn.payment = payment
    txn.paid_at = parse_datetime(data.get("paid_at") or "") or timezone.now()
    txn.save()
    return txn
