"""Recording page views and conversions without cookies or stored IP addresses."""
import contextvars
import hashlib
import re
from urllib.parse import parse_qs, urlsplit

from django.conf import settings
from django.utils import timezone

current_request = contextvars.ContextVar("kp_current_request", default=None)

BOT_RE = re.compile(r"bot|crawl|spider|slurp|preview|monitor|curl|wget|python|headless|lighthouse|facebookexternalhit|whatsapp|scan", re.I)
MOBILE_RE = re.compile(r"Mobi|Android.+Mobile|iPhone|iPod|Opera Mini|IEMobile", re.I)
TABLET_RE = re.compile(r"iPad|Tablet|Android(?!.*Mobile)", re.I)
SEARCH = ("google.", "bing.", "duckduckgo.", "yahoo.", "yandex.", "ecosia.", "baidu.", "brave.")
SOCIAL = ("facebook.", "fb.", "instagram.", "t.co", "twitter.", "x.com", "linkedin.", "tiktok.", "youtube.", "whatsapp.", "wa.me", "telegram.", "pinterest.")
SKIP_PREFIXES = ("/dashboard", "/static", "/media", "/healthz", "/portal", "/job/", "/sw/job/", "/assistant", "/push", "/sw.js",
                 "/manifest", "/robots.txt", "/sitemap", "/favicon", "/pay/", "/sw/pay/", "/review/", "/sw/review/")


def visitor_id(request):
    from apps.core.utils import get_client_ip
    raw = f"{get_client_ip(request)}|{request.META.get('HTTP_USER_AGENT', '')[:300]}|{timezone.localdate()}|{settings.SECRET_KEY}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def opted_out(request):
    return request.META.get("HTTP_DNT") == "1" or request.META.get("HTTP_SEC_GPC") == "1"


def should_record(request, response):
    if request.method != "GET" or response.status_code != 200:
        return False
    if not response.get("Content-Type", "").startswith("text/html"):
        return False
    path = request.path
    admin = "/" + settings.ADMIN_URL.lstrip("/")
    if path.startswith(SKIP_PREFIXES) or path.startswith(admin):
        return False
    user = getattr(request, "user", None)
    if user is not None and user.is_authenticated and getattr(user, "user_type", "") == "staff":
        return False
    ua = request.META.get("HTTP_USER_AGENT", "")
    if not ua or BOT_RE.search(ua) or opted_out(request):
        return False
    return True


def classify(request):
    ref = request.META.get("HTTP_REFERER", "")
    host = (urlsplit(ref).hostname or "").lower()
    own = (request.get_host() or "").split(":")[0].lower()
    qs = parse_qs(urlsplit(request.get_full_path()).query)
    utm_source = (qs.get("utm_source") or [""])[0][:60]
    utm_campaign = (qs.get("utm_campaign") or [""])[0][:60]
    if utm_source or utm_campaign:
        return "campaign", host[:100], utm_source, utm_campaign
    if not host:
        return "direct", "", "", ""
    if host == own or host.endswith("." + own):
        return "internal", "", "", ""
    if any(s in host for s in SEARCH):
        return "search", host[:100], "", ""
    if any(s in host for s in SOCIAL):
        return "social", host[:100], "", ""
    return "referral", host[:100], "", ""


def device(request):
    ua = request.META.get("HTTP_USER_AGENT", "")
    if TABLET_RE.search(ua):
        return "tablet"
    return "mobile" if MOBILE_RE.search(ua) else "desktop"


def clean_path(path):
    # Collapse long ids so pages group sensibly; never keep query strings.
    path = re.sub(r"/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/", "/<id>/", path)
    return path[:200]


def record_view(request):
    from .models import PageView
    now = timezone.localtime()
    vid = visitor_id(request)
    source, host, utm_s, utm_c = classify(request)
    first = not PageView.objects.filter(day=now.date(), visitor=vid).exists()
    if source == "internal" and first:
        source = "direct"
    lang = "sw" if request.path.startswith("/sw/") else "en"
    PageView.objects.create(day=now.date(), hour=now.hour, path=clean_path(request.path), lang=lang, visitor=vid, is_entry=first,
                            source=source, referrer_host=host, utm_source=utm_s, utm_campaign=utm_c, device=device(request))


def record_conversion(kind, path=""):
    """Called from signals. Uses the request being handled (if any) to link the conversion to today's entry page."""
    from .models import Conversion, PageView
    request = current_request.get()
    if request is not None and opted_out(request):
        return None
    vid = visitor_id(request) if request is not None else ""
    entry = PageView.objects.filter(day=timezone.localdate(), visitor=vid, is_entry=True).first() if vid else None
    if not path and request is not None:
        referer = request.META.get("HTTP_REFERER", "")
        path = (urlsplit(referer).path if referer else "") or request.path
    return Conversion.objects.create(
        day=timezone.localdate(), kind=kind, visitor=vid,
        path=clean_path(path or ""),
        entry_path=entry.path if entry else "", source=entry.source if entry else "", utm_campaign=entry.utm_campaign if entry else "")
