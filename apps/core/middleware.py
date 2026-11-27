"""
Security headers.

Content-Security-Policy with a per-request nonce: only our own scripts and
inline scripts carrying the nonce can run, which blocks injected scripts
(XSS). Payment checkout happens on Paystack's own domain via redirect, so
no third-party script is ever loaded into our pages.
"""
import secrets

from django.conf import settings


class SecurityHeadersMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.admin_prefix = "/" + settings.ADMIN_URL.lstrip("/")

    def __call__(self, request):
        request.csp_nonce = secrets.token_urlsafe(16)
        response = self.get_response(request)
        if not request.path.startswith(self.admin_prefix):  # Django admin keeps its own defaults
            nonce = request.csp_nonce
            policy = [
                "default-src 'self'",
                f"script-src 'self' 'nonce-{nonce}'",
                "style-src 'self' 'unsafe-inline'",
                "img-src 'self' data: blob: https://tile.openstreetmap.org",
                "font-src 'self'",
                "connect-src 'self'",
                "frame-src https://www.google.com https://maps.google.com",
                "form-action 'self' https://checkout.paystack.com https://*.paystack.com https://*.paystack.co",
                "frame-ancestors 'none'",
                "base-uri 'self'",
                "object-src 'none'",
                "manifest-src 'self'",
                "worker-src 'self'",
            ]
            if not settings.DEBUG:
                policy.append("upgrade-insecure-requests")
            response.setdefault("Content-Security-Policy", "; ".join(policy))
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=(self), payment=(self), usb=()")
        response.setdefault("Cross-Origin-Resource-Policy", "same-origin")
        return response


def csp_nonce(request):
    """Context processor: {{ csp_nonce }} for inline <script> tags."""
    return {"csp_nonce": getattr(request, "csp_nonce", "")}



class AdminIPAllowlistMiddleware:
    """Hide the Django admin (404) from any IP not in ADMIN_ALLOWED_IPS, when that setting is non-empty."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.conf import settings
        from django.http import Http404

        from apps.core.utils import get_client_ip
        allowed = getattr(settings, "ADMIN_ALLOWED_IPS", [])
        if allowed and request.path.startswith("/" + settings.ADMIN_URL) and get_client_ip(request) not in allowed:
            raise Http404
        return self.get_response(request)



class SiteLanguageMiddleware:
    """Pick the language from the URL only: /sw/... is Kiswahili, everything
    else is English. Browser language and cookies are ignored on purpose so the
    dashboard, portal and admin never switch language unexpectedly, and every
    page has one stable address per language (good for sharing and search)."""

    PREFIX = "/sw/"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from django.utils import translation
        from django.conf import settings
        lang = "sw" if (request.path_info + "/").startswith(self.PREFIX) else settings.LANGUAGE_CODE
        translation.activate(lang)
        request.LANGUAGE_CODE = lang
        response = self.get_response(request)
        response.headers.setdefault("Content-Language", lang)
        translation.deactivate()
        return response
