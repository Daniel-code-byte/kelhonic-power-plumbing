"""Owner-only Django admin.

- Only active superusers can open the admin (ordinary staff use the staff dashboard).
- The admin's own login page is replaced by the staff sign-in page, so every sign-in goes
  through the same lockout, audit logging and forced-password-change rules.
- Optional IP allowlist (ADMIN_ALLOWED_IPS) is enforced by AdminIPAllowlistMiddleware.
"""
from urllib.parse import quote

from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme


def secure_admin_site(site):
    site.has_permission = lambda request: bool(request.user.is_active and request.user.is_superuser)

    def login(request, extra_context=None):
        target = request.GET.get("next") or reverse("admin:index")
        if not url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
            target = reverse("admin:index")
        if request.user.is_authenticated:
            if request.user.is_active and request.user.is_superuser:
                return redirect(target)
            raise PermissionDenied("The back office is restricted to the platform owner.")
        return redirect(f"{reverse('dashboard:login')}?next={quote(target)}")

    site.login = login
    return site
