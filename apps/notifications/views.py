"""Installable web app (PWA) endpoints and web-push subscription management."""
import json

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.templatetags.static import static
from django.views.decorators.cache import cache_control
from django.views.decorators.http import require_POST

from .models import PushSubscription
from .services import push_enabled


@cache_control(max_age=3600, public=True)
def manifest(request):
    from apps.core.models import WebsiteSetting

    site = WebsiteSetting.load()
    data = {
        "name": site.company_name, "short_name": "Kelhonic", "description": site.slogan,
        "id": "/?source=pwa", "start_url": "/?source=pwa", "scope": "/", "display": "standalone",
        "display_override": ["standalone", "minimal-ui"], "orientation": "portrait-primary",
        "categories": ["business", "utilities"],
        "background_color": "#102B50", "theme_color": "#102B50", "lang": "en",
        "icons": [
            {"src": static("images/icons/icon-192.png"), "sizes": "192x192", "type": "image/png"},
            {"src": static("images/icons/icon-512.png"), "sizes": "512x512", "type": "image/png"},
            {"src": static("images/icons/icon-maskable-512.png"), "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
        ],
        "shortcuts": [
            {"name": "Request a technician now", "short_name": "Request now", "url": "/request/?source=pwa",
             "icons": [{"src": static("images/icons/icon-192.png"), "sizes": "192x192"}]},
            {"name": "Book a visit for later", "short_name": "Book later", "url": "/request/?when=later&source=pwa"},
            {"name": "Find an electrician", "short_name": "Electrician", "url": "/find/?trade=electrician&source=pwa",
             "icons": [{"src": static("images/icons/icon-192.png"), "sizes": "192x192"}]},
            {"name": "Find a plumber", "short_name": "Plumber", "url": "/find/?trade=plumber&source=pwa",
             "icons": [{"src": static("images/icons/icon-192.png"), "sizes": "192x192"}]},
            {"name": "My jobs", "url": "/portal/jobs/"},
            {"name": "Check a receipt", "url": "/verify/"},
            {"name": "Technician field page", "url": "/dashboard/field/"},
        ],
    }
    if settings.ANDROID_PACKAGE_NAME:   # the Google Play app, once it exists
        data["related_applications"] = [{"platform": "play", "id": settings.ANDROID_PACKAGE_NAME,
                                         "url": f"https://play.google.com/store/apps/details?id={settings.ANDROID_PACKAGE_NAME}"}]
    return HttpResponse(json.dumps(data), content_type="application/manifest+json")


_ASSET_HASH = {}


def _asset_hash():
    """Short fingerprint of the cached static files, so returning visitors get new CSS/JS automatically
    whenever a file changes (no need to bump PWA_CACHE_VERSION by hand)."""
    import hashlib
    from django.contrib.staticfiles import finders
    from django.contrib.staticfiles.storage import staticfiles_storage
    names = ["css/site.css", "css/find.css", "css/chat.css", "js/kp-chat.js", "js/kp-estimate.js", "js/kp-request.js", "js/kp-find.js", "css/dashboard.css", "css/portal.css", "css/fonts.css",
             "js/site.js", "js/pwa.js", "js/kp-motion.js", "js/dashboard.js"]
    h = hashlib.md5(usedforsecurity=False)
    for n in names:
        path = finders.find(n)
        if not path:
            try:
                path = staticfiles_storage.path(n)
            except Exception:
                path = None
        try:
            with open(path, "rb") as f:
                h.update(f.read())
        except (OSError, TypeError):
            h.update(n.encode())
    return h.hexdigest()[:8]


@cache_control(max_age=0, no_cache=True)
def service_worker(request):
    if settings.DEBUG or "v" not in _ASSET_HASH:
        _ASSET_HASH["v"] = _asset_hash()
    version = f"{settings.PWA_CACHE_VERSION}-{_ASSET_HASH['v']}"
    resp = render(request, "pwa/sw.js", {"version": version}, content_type="application/javascript")
    resp["Service-Worker-Allowed"] = "/"
    return resp


def offline(request):
    return render(request, "pwa/offline.html")


@login_required
def push_config(request):
    return JsonResponse({"enabled": push_enabled(), "publicKey": settings.VAPID_PUBLIC_KEY if push_enabled() else ""})


@require_POST
@login_required
def push_subscribe(request):
    if not push_enabled():
        return JsonResponse({"ok": False, "error": "Push notifications are not configured."}, status=400)
    try:
        data = json.loads(request.body)
        endpoint = data["endpoint"]
        keys = data["keys"]
        if not endpoint.startswith("https://"):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return JsonResponse({"ok": False, "error": "Invalid subscription."}, status=400)
    PushSubscription.objects.update_or_create(
        endpoint=endpoint[:600],
        defaults={"user": request.user, "p256dh": keys.get("p256dh", "")[:200], "auth": keys.get("auth", "")[:100],
                  "user_agent": request.META.get("HTTP_USER_AGENT", "")[:300]},
    )
    return JsonResponse({"ok": True})


@require_POST
@login_required
def push_unsubscribe(request):
    try:
        endpoint = json.loads(request.body).get("endpoint", "")
    except ValueError:
        endpoint = ""
    PushSubscription.objects.filter(user=request.user, endpoint=endpoint).delete()
    return JsonResponse({"ok": True})
