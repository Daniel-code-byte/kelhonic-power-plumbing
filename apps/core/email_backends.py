"""
Email through Brevo's web API (HTTPS) instead of SMTP.

Why: Render's free web services block the SMTP ports (25, 465, 587), so a normal mail server
cannot be reached from the live site. Brevo's API goes over ordinary HTTPS (port 443), which is
allowed. Brevo's free plan sends 300 emails a day.

Turn it on by setting BREVO_API_KEY (Brevo → SMTP & API → API keys) and DEFAULT_FROM_EMAIL to a
sender address you have verified in Brevo (Brevo → Senders, domains & dedicated IPs).
Every Django email — password resets, quotes, invoices with PDF attachments, alerts — goes
through this backend unchanged.
"""
import base64
import logging
from email.utils import parseaddr

import requests
from django.conf import settings
from django.core.mail.backends.base import BaseEmailBackend

log = logging.getLogger(__name__)
API_URL = "https://api.brevo.com/v3/smtp/email"


def _person(address):
    name, email = parseaddr(address)
    return {"email": email, "name": name} if name else {"email": email}


class BrevoEmailBackend(BaseEmailBackend):
    def __init__(self, fail_silently=False, api_key=None, **kwargs):
        super().__init__(fail_silently=fail_silently, **kwargs)
        self.api_key = api_key or getattr(settings, "BREVO_API_KEY", "")
        self.timeout = getattr(settings, "EMAIL_TIMEOUT", 15) or 15

    def payload(self, message):
        html = None
        for content, mimetype in getattr(message, "alternatives", []) or []:
            if mimetype == "text/html":
                html = content
        if message.content_subtype == "html":
            html, text = message.body, None
        else:
            text = message.body
        data = {
            "sender": _person(message.from_email or settings.DEFAULT_FROM_EMAIL),
            "to": [_person(a) for a in message.to],
            "subject": message.subject,
            # Brevo requires htmlContent; plain-text emails are wrapped so line breaks survive.
            "htmlContent": html or "<pre style=\"font-family:inherit;white-space:pre-wrap\">"
                           + _escape(text or "") + "</pre>",
        }
        if text:
            data["textContent"] = text
        if message.cc:
            data["cc"] = [_person(a) for a in message.cc]
        if message.bcc:
            data["bcc"] = [_person(a) for a in message.bcc]
        if message.reply_to:
            data["replyTo"] = _person(message.reply_to[0])
        extra = {k: v for k, v in (message.extra_headers or {}).items() if k.lower() not in ("from", "to", "cc", "bcc", "reply-to", "subject")}
        if extra:
            data["headers"] = extra
        attachments = []
        for att in message.attachments:
            if isinstance(att, tuple) or hasattr(att, "filename"):
                filename, content = (att[0], att[1]) if isinstance(att, tuple) else (att.filename, att.content)
                if isinstance(content, str):
                    content = content.encode()
                attachments.append({"name": filename or "attachment", "content": base64.b64encode(content).decode()})
            else:   # a MIMEBase part
                payload = att.get_payload(decode=True) or b""
                attachments.append({"name": att.get_filename() or "attachment", "content": base64.b64encode(payload).decode()})
        if attachments:
            data["attachment"] = attachments
        return data

    def send_messages(self, email_messages):
        if not email_messages:
            return 0
        if not self.api_key:
            if not self.fail_silently:
                raise RuntimeError("BREVO_API_KEY is not set.")
            return 0
        sent = 0
        for message in email_messages:
            if not message.recipients():
                continue
            try:
                r = requests.post(API_URL, json=self.payload(message), timeout=self.timeout,
                                  headers={"api-key": self.api_key, "accept": "application/json"})
                if r.status_code >= 300:
                    raise RuntimeError(f"Brevo refused the email ({r.status_code}): {r.text[:300]}")
                sent += 1
            except Exception:
                log.exception("Email to %s could not be sent through Brevo", ", ".join(message.to))
                if not self.fail_silently:
                    raise
        return sent


def _escape(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
