"""
Pay technicians straight to M-Pesa (Safaricom Daraja "B2C").

Setup (Safaricom gives these when B2C is enabled on your paybill / B2C shortcode):
  MPESA_ENVIRONMENT          sandbox or production
  MPESA_CONSUMER_KEY / MPESA_CONSUMER_SECRET   from the Daraja app
  MPESA_B2C_SHORTCODE        the shortcode money is paid from
  MPESA_INITIATOR_NAME       the API operator user name
  MPESA_SECURITY_CREDENTIAL  the operator password encrypted with Safaricom's certificate (made on the Daraja portal)
  MPESA_CALLBACK_SECRET      any long random text; it becomes part of the result address so others can't fake results

Flow: the office taps "Pay by M-Pesa" on a payout → we ask Safaricom to send the money → Safaricom calls our result
address → on success the payout is marked paid with the M-Pesa transaction code and the technician is told;
on failure the reason is shown and the office can try again or pay another way.

Only Kenyan shilling payouts can go by M-Pesa. Every attempt is in the audit log.
"""
import logging

import requests
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action

log = logging.getLogger(__name__)
BASES = {"sandbox": "https://sandbox.safaricom.co.ke", "production": "https://api.safaricom.co.ke"}


def cfg():
    return settings.MPESA


def enabled():
    c = cfg()
    return all(c.get(k) for k in ("consumer_key", "consumer_secret", "shortcode", "initiator_name",
                                  "security_credential", "callback_secret"))


def _base():
    return BASES.get(cfg().get("environment"), BASES["sandbox"])


def phone_for(pro):
    """2547XXXXXXXX for the technician's payout number, or ValidationError."""
    raw = pro.mpesa_phone or pro.call_phone
    d = "".join(c for c in (raw or "") if c.isdigit())
    if d.startswith("0") and len(d) == 10:
        d = "254" + d[1:]
    if not (d.startswith("254") and len(d) == 12 and d[3] in "17"):
        raise ValidationError(f"{pro.display_name} has no Safaricom number for payouts. Add it on their technician profile.")
    return d


def _token():
    c = cfg()
    r = requests.get(f"{_base()}/oauth/v1/generate", params={"grant_type": "client_credentials"},
                     auth=(c["consumer_key"], c["consumer_secret"]), timeout=15)
    if r.status_code != 200:
        raise ValidationError(f"M-Pesa refused the sign-in ({r.status_code}). Check the M-Pesa keys.")
    return r.json()["access_token"]


def result_url(kind):
    return settings.SITE_URL.rstrip("/") + reverse("mpesa_b2c_callback", args=[cfg()["callback_secret"], kind])


def pay(payout, user, request=None):
    """Send a pending payout to the technician's M-Pesa. Returns the payout (status 'sent')."""
    from apps.network.models import Payout
    if not enabled():
        raise ValidationError("M-Pesa payouts aren't set up yet.")
    with transaction.atomic():
        payout = Payout.objects.select_for_update().select_related("professional", "currency", "job__invoice").get(pk=payout.pk)
        if payout.status != Payout.Status.PENDING:
            raise ValidationError("This payout is not waiting to be paid.")
        if payout.mpesa_status == "sent":
            raise ValidationError("This payout is already with M-Pesa. Wait for the result.")
        if payout.currency.code != "KES":
            raise ValidationError("Only Kenyan shilling payouts can be sent by M-Pesa.")
        if not (payout.job.invoice and payout.job.invoice.status == payout.job.invoice.Status.PAID):
            raise ValidationError("The customer's invoice is not fully paid, so the technician can't be paid yet.")
        amount = int(payout.amount)
        if amount < 10 or amount != payout.amount:
            raise ValidationError("M-Pesa needs a whole amount of at least KES 10.")
        phone = phone_for(payout.professional)
        payout.mpesa_status, payout.mpesa_phone, payout.mpesa_sent_at, payout.mpesa_sent_by = "sent", phone, timezone.now(), user
        payout.mpesa_result = ""
        payout.save(update_fields=["mpesa_status", "mpesa_phone", "mpesa_sent_at", "mpesa_sent_by", "mpesa_result", "updated_at"])
    c = cfg()
    body = {
        "InitiatorName": c["initiator_name"], "SecurityCredential": c["security_credential"], "CommandID": "BusinessPayment",
        "Amount": amount, "PartyA": c["shortcode"], "PartyB": phone,
        "Remarks": f"Kelhonic payout {payout.reference}"[:100], "Occasion": payout.job.reference[:100],
        "QueueTimeOutURL": result_url("timeout"), "ResultURL": result_url("result"),
    }
    try:
        r = requests.post(f"{_base()}/mpesa/b2c/v1/paymentrequest", json=body, timeout=20,
                          headers={"Authorization": f"Bearer {_token()}"})
        data = r.json() if r.content else {}
    except ValidationError as e:
        _failed(payout, " ".join(e.messages))
        raise
    except Exception as exc:
        log.exception("M-Pesa B2C request failed for %s", payout.reference)
        _failed(payout, "Couldn't reach M-Pesa. Try again in a few minutes.")
        raise ValidationError("Couldn't reach M-Pesa. Try again in a few minutes.") from exc
    if str(data.get("ResponseCode")) != "0":
        reason = data.get("errorMessage") or data.get("ResponseDescription") or f"Error {r.status_code}"
        _failed(payout, reason)
        raise ValidationError(f"M-Pesa didn't accept the payment: {reason}")
    payout.mpesa_conversation_id = data.get("ConversationID", "")[:100]
    payout.mpesa_originator_id = data.get("OriginatorConversationID", "")[:100]
    payout.save(update_fields=["mpesa_conversation_id", "mpesa_originator_id", "updated_at"])
    log_action(AuditLog.Action.PAYMENT_RECORDED, request=request, user=user, obj=payout,
               details={"mpesa": "sent", "amount": str(amount), "to": phone[:6] + "…" + phone[-3:]})
    return payout


def _failed(payout, reason):
    from apps.network.models import Payout
    Payout.objects.filter(pk=payout.pk).update(mpesa_status="failed", mpesa_result=str(reason)[:300], updated_at=timezone.now())


def handle_result(data, kind):
    """Safaricom's answer. Matches it to a payout we sent; anything else is ignored."""
    from apps.network.models import Payout
    from apps.network.services import _tell_technician
    res = (data or {}).get("Result") or {}
    conv, orig = str(res.get("ConversationID", "")), str(res.get("OriginatorConversationID", ""))
    if not conv and not orig:
        return None
    with transaction.atomic():
        payout = (Payout.objects.select_for_update().select_related("job", "professional", "currency")
                  .filter(mpesa_status="sent").filter(mpesa_conversation_id=conv).first()
                  if conv else None) or (Payout.objects.select_for_update().filter(mpesa_status="sent", mpesa_originator_id=orig).first()
                                         if orig else None)
        if payout is None:
            return None
        if kind == "result" and str(res.get("ResultCode")) == "0":
            receipt = str(res.get("TransactionID", ""))[:100]
            payout.status, payout.method, payout.transaction_reference = Payout.Status.PAID, "M-Pesa", receipt
            payout.paid_at, payout.paid_by = timezone.now(), payout.mpesa_sent_by
            payout.mpesa_status, payout.mpesa_result = "", "Paid"
            payout.save()
            log_action(AuditLog.Action.PAYMENT_RECORDED, user=payout.mpesa_sent_by, obj=payout,
                       details={"mpesa": "paid", "receipt": receipt})
            _tell_technician(payout.job, f"You've been paid for {payout.job.reference}",
                             f"{payout.currency.symbol} {payout.amount:,.2f} sent to your M-Pesa ({receipt}).")
        else:
            reason = res.get("ResultDesc") or ("M-Pesa timed out" if kind == "timeout" else "M-Pesa payment failed")
            payout.mpesa_status, payout.mpesa_result = "failed", str(reason)[:300]
            payout.save(update_fields=["mpesa_status", "mpesa_result", "updated_at"])
            log_action(AuditLog.Action.PAYMENT_RECORDED, user=payout.mpesa_sent_by, obj=payout,
                       details={"mpesa": "failed", "reason": str(reason)[:200]})
    return payout
