"""Staff user management (Super Admin only)."""
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.models import Role
from apps.accounts.permissions import Perm, dashboard_required
from apps.audit.models import AuditLog
from apps.audit.services import log_action

from .forms import StaffUserCreateForm, StaffUserForm

User = get_user_model()


def _protect_owner(request, target):
    """Only the owner (a superuser) may edit or deactivate a superuser account."""
    if target.is_superuser and not request.user.is_superuser:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("The owner account can only be changed by the owner.")


def _crumbs(*extra):
    return [("Users", reverse("dashboard:users")), *extra]


@dashboard_required(Perm.MANAGE_USERS)
def user_list(request):
    qs = User.objects.filter(user_type=User.UserType.STAFF).select_related("role", "country")
    q = request.GET.get("q", "").strip()
    role = request.GET.get("role", "")
    status = request.GET.get("status", "")
    if q:
        qs = qs.filter(Q(username__icontains=q) | Q(email__icontains=q) | Q(first_name__icontains=q)
                       | Q(last_name__icontains=q) | Q(phone__icontains=q))
    if role:
        qs = qs.filter(role__code=role)
    if status == "active":
        qs = qs.filter(is_active=True)
    elif status == "inactive":
        qs = qs.filter(is_active=False)
    page = Paginator(qs.order_by("-is_active", "first_name", "last_name"), 20).get_page(request.GET.get("page"))
    return render(request, "dashboard/users/list.html", {
        "page_obj": page, "q": q, "f_role": role, "f_status": status, "roles": Role.objects.all(),
        "crumbs": [("Users", None)], "is_filtered": bool(q or role or status),
    })


@dashboard_required(Perm.MANAGE_USERS)
def user_create(request):
    form = StaffUserCreateForm(request.POST or None, acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        user = form.save()
        log_action(AuditLog.Action.USER_CREATED, request=request, obj=user, details={"role": user.role.code})
        messages.success(request, f"{user.get_full_name()} was added. They must change the temporary password at first sign-in.")
        return redirect("dashboard:users")
    return render(request, "dashboard/users/form.html", {"form": form, "is_new": True, "crumbs": _crumbs(("Add user", None))})


@dashboard_required(Perm.MANAGE_USERS)
def user_edit(request, public_id):
    target = get_object_or_404(User, public_id=public_id, user_type=User.UserType.STAFF)
    _protect_owner(request, target)
    old_role = target.role.code if target.role_id else None
    form = StaffUserForm(request.POST or None, instance=target, acting_user=request.user)
    if request.method == "POST" and form.is_valid():
        changed = form.changed_data
        user = form.save()
        if "role" in changed:
            log_action(AuditLog.Action.ROLE_CHANGED, request=request, obj=user,
                       details={"from": old_role, "to": user.role.code})
        if set(changed) - {"role"}:
            log_action(AuditLog.Action.USER_UPDATED, request=request, obj=user,
                       details={"fields": sorted(set(changed) - {"role"})})
        messages.success(request, f"Changes to {user.get_full_name()} were saved.")
        return redirect("dashboard:users")
    return render(request, "dashboard/users/form.html", {
        "form": form, "is_new": False, "target": target, "crumbs": _crumbs((target.get_full_name() or target.username, None)),
    })


@require_POST
@dashboard_required(Perm.MANAGE_USERS)
@transaction.atomic
def user_toggle_active(request, public_id):
    target = get_object_or_404(User.objects.select_for_update(), public_id=public_id, user_type=User.UserType.STAFF)
    _protect_owner(request, target)
    if target == request.user:
        messages.error(request, "You cannot deactivate your own account.")
        return redirect("dashboard:users")
    if target.is_active and target.role_id and target.role.code == Role.SUPER_ADMIN:
        remaining = User.objects.filter(is_active=True, role__code=Role.SUPER_ADMIN).exclude(pk=target.pk)
        if not remaining.exists() and not User.objects.filter(is_active=True, is_superuser=True).exclude(pk=target.pk).exists():
            messages.error(request, "At least one active Super Admin is required.")
            return redirect("dashboard:users")
    target.is_active = not target.is_active
    target.save(update_fields=["is_active"])
    action = AuditLog.Action.USER_ACTIVATED if target.is_active else AuditLog.Action.USER_DEACTIVATED
    log_action(action, request=request, obj=target)
    if not target.is_active:
        _end_sessions(target)
    messages.success(request, f"{target.get_full_name() or target.username} was {'reactivated' if target.is_active else 'deactivated'}.")
    return redirect("dashboard:users")


def _end_sessions(user):
    """Sign a deactivated user out everywhere by deleting their sessions."""
    from django.contrib.sessions.models import Session
    from django.utils import timezone

    for s in Session.objects.filter(expire_date__gt=timezone.now()).iterator():
        if s.get_decoded().get("_auth_user_id") == str(user.pk):
            s.delete()


def _readable_password():
    """A temporary password that is easy to read out over the phone: e.g. Kp-mango-7342-river."""
    import secrets
    words = ["mango", "river", "solar", "copper", "valve", "spark", "maize", "zebra", "cedar", "amber",
             "delta", "lion", "baobab", "tiger", "pipe", "metre", "falcon", "harbor", "orbit", "nile"]
    return f"Kp-{secrets.choice(words)}-{secrets.randbelow(9000) + 1000}-{secrets.choice(words)}"


@require_POST
@dashboard_required(Perm.MANAGE_USERS)
@transaction.atomic
def user_temp_password(request, public_id):
    """For staff who forgot their password and can't use the email link: a manager sets a temporary
    password, tells them by phone, and they must choose their own at the next sign-in."""
    target = get_object_or_404(User.objects.select_for_update(), public_id=public_id, user_type=User.UserType.STAFF)
    _protect_owner(request, target)
    if target == request.user:
        messages.error(request, "Use Change password for your own account.")
        return redirect("dashboard:users_edit", public_id=public_id)
    password = _readable_password()
    target.set_password(password)
    target.must_change_password = True
    target.save(update_fields=["password", "must_change_password"])
    _end_sessions(target)
    from apps.accounts import lockout
    lockout.reset(request, target.username)   # unlock them if too many wrong tries locked the account
    log_action(AuditLog.Action.PASSWORD_RESET, request=request, obj=target, details={"via": "temporary password set by manager"})
    from django.utils.cache import add_never_cache_headers
    response = render(request, "dashboard/users/temp_password.html", {
        "target": target, "password": password,
        "crumbs": _crumbs((target.get_full_name() or target.username, reverse("dashboard:users_edit", args=[target.public_id])),
                          ("Temporary password", None)),
    })
    add_never_cache_headers(response)   # the password must not stay in any cache
    return response


@require_POST
@dashboard_required(Perm.MANAGE_USERS)
def user_send_reset(request, public_id):
    from apps.accounts.reset import StaffPasswordResetForm, email_ready

    target = get_object_or_404(User, public_id=public_id, user_type=User.UserType.STAFF)
    _protect_owner(request, target)
    if not email_ready():
        messages.error(request, "Email isn't switched on for this site yet. Set a temporary password instead.")
    elif not target.email:
        messages.error(request, "This user has no email address. Add one, or set a temporary password instead.")
    else:
        form = StaffPasswordResetForm({"email": target.email})
        if form.is_valid():
            form.save(request=request, use_https=request.is_secure(),
                      email_template_name="emails/password_reset_email.txt",
                      html_email_template_name="emails/password_reset_email.html",
                      subject_template_name="emails/password_reset_subject.txt")
            log_action(AuditLog.Action.PASSWORD_RESET, request=request, obj=target, details={"via": "reset link sent by manager"})
            messages.success(request, f"A password reset link was sent to {target.email}.")
    return redirect("dashboard:users_edit", public_id=public_id)
