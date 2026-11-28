"""Staff idle timeout and the second sign-in step gate."""
import time

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect

IDLE_KEY = "kp_last_seen"


class StaffIdleTimeoutMiddleware:
    """Sign staff out of the dashboard after a period without activity (default 30 minutes)."""

    def __init__(self, get_response):
        self.get_response = get_response
        self.limit = int(getattr(settings, "STAFF_IDLE_TIMEOUT_MINUTES", 30)) * 60

    def __call__(self, request):
        user = getattr(request, "user", None)
        if self.limit and user is not None and user.is_authenticated and getattr(user, "user_type", "") == "staff" \
                and request.path.startswith("/dashboard/"):
            now = int(time.time())
            last = request.session.get(IDLE_KEY)
            if last and now - int(last) > self.limit:
                logout(request)
                messages.info(request, "You were signed out after a period of inactivity.")
                return redirect(f"/dashboard/login/?next={request.path}")
            # Automatic page refreshes (?auto=1) don't count as activity; writes are throttled to once a minute.
            if request.GET.get("auto") != "1" and (not last or now - int(last) > 60):
                request.session[IDLE_KEY] = now
        return self.get_response(request)


class StaffTwoStepRequiredMiddleware:
    """Staff (STAFF_2FA_REQUIRED) and the owner account (OWNER_2FA_REQUIRED, on by default in production)
    without two-step sign-in can only reach the setup page — in the dashboard and in the admin."""

    ALLOWED = ("/dashboard/security/two-step/", "/dashboard/logout/", "/dashboard/login/")

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated \
                and ((getattr(settings, "STAFF_2FA_REQUIRED", False) and (getattr(user, "user_type", "") == "staff" or user.is_superuser))
                     or (getattr(settings, "OWNER_2FA_REQUIRED", False) and user.is_superuser)) \
                and (request.path.startswith("/dashboard/") or request.path.startswith("/" + settings.ADMIN_URL.lstrip("/"))) \
                and not request.path.startswith(self.ALLOWED):
            from .models import StaffTOTP
            if not StaffTOTP.objects.filter(user=user, confirmed_at__isnull=False).exists():
                messages.warning(request, "Set up two-step sign-in to continue.")
                return redirect("security:two_step")
        return self.get_response(request)


class HealthCheckMiddleware:
    """Answer /healthz/ before any host or HTTPS rule runs.

    Hosting platforms (Render, Railway, load balancers) call the health check on an internal address over plain HTTP.
    Without this, SecurityMiddleware would redirect it to HTTPS or reject the internal Host header, and the platform
    would think the site is down. The response only says whether the database and cache work; it reveals nothing else.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path_info == "/healthz/" and request.method in ("GET", "HEAD"):
            from apps.security.views import healthz
            return healthz(request)
        return self.get_response(request)
