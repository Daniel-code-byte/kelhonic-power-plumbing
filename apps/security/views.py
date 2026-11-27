"""Two-step sign-in, security alerts, system status and the health endpoint."""
import time

from apps.core.utils import safe_next
from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model, login as auth_login
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET

from apps.accounts import lockout
from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.dashboard.listing import Filter, build_list

from . import backups, monitoring, totp
from .forms import CodeForm
from .models import FraudFlag, StaffTOTP

PENDING = "kp_2fa_pending"
PENDING_TTL = 300


def needs_second_step(user):
    return StaffTOTP.objects.filter(user=user, confirmed_at__isnull=False).exists()


def start_second_step(request, user, next_url):
    request.session[PENDING] = {"uid": user.pk, "next": str(next_url), "at": int(time.time()),
                                "backend": getattr(user, "backend", settings.AUTHENTICATION_BACKENDS[0])}
    return redirect("security:verify")


@never_cache
def verify(request):
    """Second step of the staff sign-in: the 6-digit code or a recovery code."""
    pending = request.session.get(PENDING)
    if not pending or int(time.time()) - pending.get("at", 0) > PENDING_TTL:
        request.session.pop(PENDING, None)
        messages.info(request, "Please sign in again.")
        return redirect("dashboard:login")
    user = get_object_or_404(get_user_model(), pk=pending["uid"], is_active=True)
    device = get_object_or_404(StaffTOTP, user=user, confirmed_at__isnull=False)
    form = CodeForm(request.POST or None)
    if request.method == "POST":
        if lockout.is_locked(request, user.username):
            messages.error(request, "Too many attempts. Try again in 15 minutes.")
        elif form.is_valid() and totp.verify_device(device, form.cleaned_data["code"]):
            lockout.reset(request, user.username)
            request.session.pop(PENDING, None)
            auth_login(request, user, backend=pending["backend"])
            if len(device.recovery_hashes) <= 2:
                messages.warning(request, f"Only {len(device.recovery_hashes)} recovery code(s) left. Make new ones under Two-step sign-in.")
            return redirect(pending["next"] or "dashboard:overview")
        else:
            if lockout.register_failure(request, user.username):
                log_action(AuditLog.Action.LOCKOUT, request=request, username=user.username)
            log_action(AuditLog.Action.LOGIN_FAILED, request=request, username=user.username, details={"reason": "wrong 2-step code"})
            form.add_error("code", "That code didn't work. Check the time on your phone is correct and try the newest code.")
    return render(request, "security/verify.html", {"form": form})


@dashboard_required()
def two_step(request):
    """Turn two-step sign-in on or off for your own account."""
    device = StaffTOTP.objects.filter(user=request.user).first()
    codes = None
    form = CodeForm(request.POST or None)
    action = request.POST.get("action")
    if request.method == "POST":
        if action == "start":
            secret = totp.new_secret()
            StaffTOTP.objects.filter(user=request.user).delete()
            device = StaffTOTP.objects.create(user=request.user, secret_encrypted=totp.encrypt(secret))
            return redirect("security:two_step")
        if action == "confirm" and device and not device.is_active and form.is_valid():
            codes = totp.confirm(device, form.cleaned_data["code"])
            if codes:
                log_action(AuditLog.Action.UPDATED, request=request, obj=request.user, details={"two_step": "enabled"})
                messages.success(request, "Two-step sign-in is on.")
            else:
                form.add_error("code", "That code didn't match. Scan the code again or check your phone's clock.")
        if action == "codes" and device and device.is_active and form.is_valid() and totp.verify_device(device, form.cleaned_data["code"]):
            codes, device.recovery_hashes = None, []
            codes, hashes = totp.new_recovery_codes()
            device.recovery_hashes = hashes
            device.save(update_fields=["recovery_hashes"])
            messages.success(request, "New recovery codes made. The old ones no longer work.")
        elif action == "codes":
            form.add_error("code", "Enter a current code from your app to make new recovery codes.")
        if action == "disable" and device and device.is_active:
            if form.is_valid() and totp.verify_device(device, form.cleaned_data["code"]):
                device.delete()
                log_action(AuditLog.Action.UPDATED, request=request, obj=request.user, details={"two_step": "disabled"})
                messages.success(request, "Two-step sign-in is off.")
                return redirect("security:two_step")
            form.add_error("code", "Enter a current code from your app to turn two-step sign-in off.")
        if codes is None and not form.errors:
            return redirect("security:two_step")
        device = StaffTOTP.objects.filter(user=request.user).first()
    ctx = {"device": device, "codes": codes, "form": form, "required": getattr(settings, "STAFF_2FA_REQUIRED", False),
           "crumbs": [("Two-step sign-in", None)]}
    if device and not device.is_active:
        secret = totp.decrypt(device.secret_encrypted)
        ctx.update(secret=" ".join(secret[i:i + 4] for i in range(0, len(secret), 4)),
                   qr=totp.qr_svg(totp.otpauth_uri(secret, request.user.username)))
    return render(request, "security/two_step.html", ctx)


@dashboard_required(Perm.MANAGE_USERS)
def reset_two_step(request, user_id):
    """An administrator removes a colleague's two-step sign-in (e.g. lost phone)."""
    if request.method != "POST":
        return redirect("dashboard:users")
    u = get_object_or_404(get_user_model(), pk=user_id)
    StaffTOTP.objects.filter(user=u).delete()
    log_action(AuditLog.Action.UPDATED, request=request, obj=u, details={"two_step": "reset by administrator"})
    messages.success(request, f"Two-step sign-in removed for {u.get_full_name() or u.username}. They should set it up again.")
    return redirect(safe_next(request, request.POST.get("next"), "security:status"))


@dashboard_required(Perm.VIEW_SYSTEM)
def alerts(request):
    if request.method == "POST" and request.POST.get("action") == "scan":
        from .fraud import scan
        new = scan(notify=False)
        messages.success(request, f"Scan finished: {len(new)} new alert{'s' if len(new) != 1 else ''}.")
        return redirect("security:alerts")
    qs = FraudFlag.objects.select_related("handled_by")
    if not request.GET.get("status"):
        qs = qs.filter(status__in=[FraudFlag.Status.OPEN, FraudFlag.Status.INVESTIGATING])
    qs, page, ctx = build_list(request, qs, search_fields=["title", "detail"],
                               filters=[Filter("status", "Status", "status", FraudFlag.Status.choices, "Open and investigating"),
                                        Filter("severity", "Severity", "severity", FraudFlag.Severity.choices, "All severities")],
                               order=["status", "severity", "-created_at"])
    ctx.update({"page_title": "Security alerts", "crumbs": [("Security alerts", None)],
                "page_intro": "Patterns worth a second look: self-dealing, direct-payment reports, unusual refunds, sign-in attacks. Leads, not verdicts.",
                "search_placeholder": "Search alerts", "empty_icon": "shield-check", "empty_title": "No open alerts",
                "empty_text": "The daily scan found nothing that needs checking."})
    return render(request, "security/alerts.html", ctx)


@dashboard_required(Perm.VIEW_SYSTEM)
def alert_update(request, pk):
    flag = get_object_or_404(FraudFlag, pk=pk)
    if request.method == "POST":
        status = request.POST.get("status")
        if status in FraudFlag.Status.values:
            flag.status, flag.handled_by = status, request.user
            flag.note = request.POST.get("note", "")[:300] or flag.note
            flag.save()
            log_action(AuditLog.Action.STATUS_CHANGED, request=request, obj=flag, details={"to": status})
            messages.success(request, "Alert updated.")
    return redirect(safe_next(request, request.POST.get("next"), "security:alerts"))


@dashboard_required(Perm.VIEW_SYSTEM)
def status(request):
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "backup" and has_perm(request.user, Perm.MANAGE_USERS):
            rec = backups.run()
            if rec.status == "ok":
                from . import offsite
                offsite.upload(rec)
            log_action(AuditLog.Action.CREATED, request=request, obj=rec, details={"backup": rec.status})
            (messages.success if rec.status == "ok" else messages.error)(
                request, "Backup completed." if rec.status == "ok" else f"Backup failed: {rec.error[:200]}")
        elif action == "resolve_error":
            from .models import ErrorEvent
            ErrorEvent.objects.filter(pk=request.POST.get("pk")).update(is_resolved=True)
        return redirect("security:status")
    return render(request, "security/status.html", {**monitoring.status(), "can_backup": has_perm(request.user, Perm.MANAGE_USERS),
                                                    "crumbs": [("System status", None)]})


@require_GET
@never_cache
def healthz(request):
    ok, checks = monitoring.health()
    return JsonResponse({"status": "ok" if ok else "error", **checks}, status=200 if ok else 503)
