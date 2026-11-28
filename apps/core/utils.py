"""Shared helpers: reference numbers, client IP, rate limiting, email."""
import logging
import secrets

from django.conf import settings
from django.core.cache import cache
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.html import strip_tags

logger = logging.getLogger(__name__)

_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # no ambiguous 0/O/1/I


def generate_reference(model, prefix, field="reference", length=5):
    """
    Generate a unique, non-sequential reference such as KPP-ENQ-20261121-7QK4M.
    Non-sequential so references don't leak business volume.
    """
    date_part = timezone.localdate().strftime("%Y%m%d")
    for _ in range(20):
        token = "".join(secrets.choice(_ALPHABET) for _ in range(length))
        ref = f"KPP-{prefix}-{date_part}-{token}"
        if not model.objects.filter(**{field: ref}).exists():
            return ref
    raise RuntimeError("Could not generate a unique reference.")


def get_client_ip(request):
    """
    The visitor's IP address, used for rate limits, lockouts and audit logs.

    X-Forwarded-For is trusted only when the request came through our own proxy (Nginx on the
    same machine, via 127.0.0.1 or the Gunicorn unix socket). Otherwise anyone could send a fake
    header to dodge rate limits. The right-most address is the one Nginx added.
    """
    remote = (request.META.get("REMOTE_ADDR") or "").strip()
    xff = request.META.get("HTTP_X_FORWARDED_FOR")
    if xff and _is_trusted_proxy(remote):
        return xff.split(",")[-1].strip()[:45]
    return remote[:45]


def _is_trusted_proxy(remote):
    """TRUSTED_PROXIES holds exact addresses and/or networks such as 10.0.0.0/8 (a hosting provider's load balancers)."""
    import ipaddress
    entries = getattr(settings, "TRUSTED_PROXIES", ["127.0.0.1", "::1", ""])
    if remote in entries:
        return True
    try:
        ip = ipaddress.ip_address(remote)
    except ValueError:
        return False
    for e in entries:
        if "/" in e:
            try:
                if ip in ipaddress.ip_network(e, strict=False):
                    return True
            except ValueError:
                continue
    return False


def is_rate_limited(request, scope):
    """Simple fixed-window limiter keyed by scope + client IP."""
    limit, window = settings.FORM_RATE_LIMITS.get(scope, (10, 3600))
    key = f"ratelimit:{scope}:{get_client_ip(request)}"
    added = cache.add(key, 1, window)
    if added:
        return False
    try:
        count = cache.incr(key)
    except ValueError:
        cache.set(key, 1, window)
        return False
    return count > limit


def send_templated_email(subject, template, context, to, reply_to=None, attachments=None, headers=None):
    """
    Render an HTML email template and send it. Failures are logged, never
    raised, so a mail outage cannot break form submission.
    Returns True if handed to the backend successfully.
    """
    recipients = [t for t in (to if isinstance(to, (list, tuple)) else [to]) if t]
    if not recipients:
        return False
    from .models import WebsiteSetting

    ctx = {"site": WebsiteSetting.load(), "site_url": settings.SITE_URL.rstrip("/"), **context}
    html = render_to_string(template, ctx)
    msg = EmailMultiAlternatives(
        subject=subject,
        body=strip_tags(html),
        from_email=settings.DEFAULT_FROM_EMAIL,
        to=recipients,
        reply_to=reply_to,
        headers=headers or None,
    )
    msg.attach_alternative(html, "text/html")
    for name, content, mimetype in attachments or []:
        msg.attach(name, content, mimetype)
    try:
        msg.send(fail_silently=False)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("Email '%s' to %s failed", subject, recipients)
        return False


def split_lines(text):
    """Turn a newline-separated TextField into a clean list."""
    return [line.strip(" -•\t") for line in (text or "").splitlines() if line.strip(" -•\t")]


def json_for_script(data):
    """JSON that is safe to place inside a <script> tag (e.g. JSON-LD): escapes <, > and & so text
    such as "</script>" in a name can never break out of the tag."""
    import json
    from django.utils.safestring import mark_safe
    out = json.dumps(data, ensure_ascii=False, default=str)
    out = out.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    out = out.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029")
    return mark_safe(out)  # noqa: S308 - every HTML-significant character is escaped above


def safe_next(request, value, default, prefix="/dashboard/"):
    """Where to go after a form: `value` only if it is a page on this site under `prefix`,
    otherwise `default`. Stops crafted links from bouncing staff to another website."""
    from django.utils.http import url_has_allowed_host_and_scheme
    value = (value or "").strip()
    if value and "\\" not in value and value.startswith(prefix) \
            and url_has_allowed_host_and_scheme(value, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        return value
    return default
