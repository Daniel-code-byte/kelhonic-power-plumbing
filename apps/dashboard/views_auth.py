"""Dashboard authentication: login with lockout, logout, password change/reset."""
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth import views as auth_views
from django.shortcuts import redirect, render
from django.urls import reverse_lazy
from django.utils.decorators import method_decorator
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from apps.accounts import lockout
from apps.accounts.permissions import is_dashboard_user
from apps.accounts.reset import StaffPasswordResetForm, email_ready
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.utils import is_rate_limited

from .forms import DashboardLoginForm

LOCKED_MESSAGE = "Too many failed sign-in attempts. For your security, try again in 15 minutes or reset your password."


def _safe_next(request):
    nxt = request.POST.get("next") or request.GET.get("next") or ""
    if not url_has_allowed_host_and_scheme(nxt, {request.get_host()}, request.is_secure()):
        return reverse_lazy("dashboard:overview")
    if nxt.startswith("/dashboard/"):
        return nxt
    from django.conf import settings
    if nxt.startswith("/" + settings.ADMIN_URL) and request.user.is_superuser:  # owner returning to the admin
        return nxt
    return reverse_lazy("dashboard:overview")


@sensitive_post_parameters("password")
@csrf_protect
@never_cache
def login_view(request):
    if request.user.is_authenticated and is_dashboard_user(request.user):
        return redirect("dashboard:overview")

    form = DashboardLoginForm(request, data=request.POST or None)
    if request.method == "POST":
        username = request.POST.get("username", "")
        if lockout.is_locked(request, username):
            form = DashboardLoginForm(request)
            form.initial["username"] = username
            messages.error(request, LOCKED_MESSAGE)
        elif form.is_valid():
            user = form.get_user()
            if not is_dashboard_user(user):
                lockout.register_failure(request, username)
                log_action(AuditLog.Action.LOGIN_FAILED, request=request, username=username[:150],
                           details={"reason": "no dashboard access"})
                messages.error(request, "This account does not have access to the staff dashboard.")
            else:
                lockout.reset(request, username)
                from apps.security.views import needs_second_step, start_second_step
                if needs_second_step(user):
                    return start_second_step(request, user, _safe_next(request))
                auth_login(request, user)  # rotates the session key; audit via signal
                return redirect(_safe_next(request))
        else:
            triggered = lockout.register_failure(request, username)
            log_action(AuditLog.Action.LOGIN_FAILED, request=request, username=username[:150])
            if triggered:
                log_action(AuditLog.Action.LOCKOUT, request=request, username=username[:150])
                messages.error(request, LOCKED_MESSAGE)
    return render(request, "dashboard/auth/login.html", {"form": form, "next": request.GET.get("next", "")})


@require_POST
def logout_view(request):
    auth_logout(request)  # flushes the session; audit via signal
    messages.success(request, "You have been signed out.")
    return redirect("dashboard:login")


@method_decorator(never_cache, name="dispatch")
class PasswordChangeView(auth_views.PasswordChangeView):
    template_name = "dashboard/auth/password_change.html"
    success_url = reverse_lazy("dashboard:overview")

    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for f in form.fields.values():
            f.widget.attrs.setdefault("class", "form-control")
        return form

    def form_valid(self, form):
        response = super().form_valid(form)
        user = self.request.user
        if user.must_change_password:
            user.must_change_password = False
            user.save(update_fields=["must_change_password"])
        log_action(AuditLog.Action.PASSWORD_CHANGE, request=self.request, user=user)
        messages.success(self.request, "Your password has been changed.")
        return response


class _BootstrapFormMixin:
    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for f in form.fields.values():
            f.widget.attrs.setdefault("class", "form-control")
        return form


class PasswordResetView(_BootstrapFormMixin, auth_views.PasswordResetView):
    template_name = "dashboard/auth/password_reset.html"
    email_template_name = "emails/password_reset_email.txt"
    html_email_template_name = "emails/password_reset_email.html"
    subject_template_name = "emails/password_reset_subject.txt"
    success_url = reverse_lazy("dashboard:password_reset_done")
    form_class = StaffPasswordResetForm

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["email_ready"] = email_ready()
        return ctx

    def post(self, request, *args, **kwargs):
        if not email_ready():   # don't pretend a link was sent when the site cannot send email
            return self.get(request, *args, **kwargs)
        return super().post(request, *args, **kwargs)

    def form_valid(self, form):
        if is_rate_limited(self.request, "password_reset"):
            messages.error(self.request, "Too many reset requests. Please try again later.")
            return self.form_invalid(form)
        log_action(AuditLog.Action.PASSWORD_RESET, request=self.request,
                   username=form.cleaned_data.get("email", "")[:150])
        return super().form_valid(form)  # always shows the same "done" page: no account enumeration


class PasswordResetConfirmView(_BootstrapFormMixin, auth_views.PasswordResetConfirmView):
    template_name = "dashboard/auth/password_reset_confirm.html"
    success_url = reverse_lazy("dashboard:password_reset_complete")

    def form_valid(self, form):
        response = super().form_valid(form)
        user = form.user
        if user.must_change_password:
            user.must_change_password = False
            user.save(update_fields=["must_change_password"])
        log_action(AuditLog.Action.PASSWORD_CHANGE, request=self.request, user=user, details={"via": "reset link"})
        return response
