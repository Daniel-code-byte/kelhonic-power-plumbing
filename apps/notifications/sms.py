"""
Text messages through Africa's Talking (works in Kenya and Nigeria, over HTTPS so it also works on Render's free plan).

Turn it on with AFRICASTALKING_USERNAME and AFRICASTALKING_API_KEY (and AFRICASTALKING_SENDER_ID once Africa's
Talking approves a sender name like KELHONIC). Without a key nothing is sent and every call returns "off".

Every message is logged in SmsMessage with the cost Africa's Talking reports. A number gets at most
SMS["max_per_number_per_day"] messages a day, so a bug or an abuser can't run up the bill.
"""
import logging
from datetime import timedelta

import requests
from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .models import SmsMessage

log = logging.getLogger(__name__)

LIVE_URL = "https://api.africastalking.com/version1/messaging"
SANDBOX_URL = "https://api.sandbox.africastalking.com/version1/messaging"
COUNTRY_CODES = {"KE": "254", "NG": "234"}


def sms_enabled():
    return bool(settings.SMS.get("api_key"))


def normalise(phone, country_code="KE"):
    """'0712 345 678' -> '+254712345678'; '+234 805…' stays international. None if it doesn't look like a mobile."""
    digits = "".join(c for c in (phone or "") if c.isdigit())
    if not digits:
        return None
    if digits.startswith("0"):
        digits = COUNTRY_CODES.get(country_code, "254") + digits[1:]
    elif len(digits) == 9 and country_code == "KE":
        digits = "254" + digits
    if not 11 <= len(digits) <= 15:
        return None
    return "+" + digits


def _sent_today(to):
    return SmsMessage.objects.filter(to=to, status=SmsMessage.Status.SENT,
                                     created_at__gte=timezone.now() - timedelta(hours=24)).count()


def send_sms(phone, text, *, purpose="", country_code="KE"):
    """Send now. Returns 'sent', 'failed', 'skipped' or 'off'."""
    if not sms_enabled():
        return "off"
    to = normalise(phone, country_code)
    if not to:
        return "skipped"
    text = text.strip()[:459]   # at most 3 SMS parts
    if _sent_today(to) >= settings.SMS.get("max_per_number_per_day", 8):
        SmsMessage.objects.create(to=to, body=text, purpose=purpose[:40], status=SmsMessage.Status.SKIPPED,
                                  error="Daily limit for this number reached")
        return "skipped"
    username = settings.SMS.get("username") or "sandbox"
    data = {"username": username, "to": to, "message": text}
    if settings.SMS.get("sender_id"):
        data["from"] = settings.SMS["sender_id"]
    url = SANDBOX_URL if username == "sandbox" else LIVE_URL
    try:
        r = requests.post(url, data=data, timeout=12,
                          headers={"apiKey": settings.SMS["api_key"], "Accept": "application/json"})
        body = r.json() if r.content else {}
        rec = ((body.get("SMSMessageData") or {}).get("Recipients") or [{}])[0]
        ok = r.status_code < 300 and rec.get("statusCode") in (100, 101, 102)
        SmsMessage.objects.create(
            to=to, body=text, purpose=purpose[:40], status=SmsMessage.Status.SENT if ok else SmsMessage.Status.FAILED,
            provider_id=str(rec.get("messageId", ""))[:100], cost=str(rec.get("cost", ""))[:30],
            error="" if ok else (rec.get("status") or (body.get("SMSMessageData") or {}).get("Message") or r.text)[:300])
        return "sent" if ok else "failed"
    except Exception as exc:
        log.exception("SMS to %s failed", to)
        SmsMessage.objects.create(to=to, body=text, purpose=purpose[:40], status=SmsMessage.Status.FAILED, error=str(exc)[:300])
        return "failed"


def send_sms_later(phone, text, *, purpose="", country_code="KE"):
    """Send once the current database transaction has been saved (so a rolled-back action never texts anyone)."""
    if sms_enabled():
        transaction.on_commit(lambda: send_sms(phone, text, purpose=purpose, country_code=country_code))
