"""Call desk in the staff dashboard: the queue, one call at a time, inbound calls and a summary."""
from datetime import datetime, timedelta
from urllib.parse import quote

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.exceptions import PermissionDenied
from django.db.models import Avg, Case, Count, DurationField, ExpressionWrapper, F, IntegerField, Q, Value, When
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.dashboard.forms_helpers import render_form
from apps.dashboard.listing import Filter, build_list

from . import hours, services
from .forms import CompleteForm, InboundCallForm, LogCallForm, desk_agents
from .models import CallAttempt, CallbackRequest

S = CallbackRequest.Status

VIEWS = [
    ("open", "All open"),
    ("mine", "My calls"),
    ("waiting", "Not taken"),
    ("overdue", "Overdue"),
    ("scheduled", "Call again later"),
    ("done", "Finished"),
    ("all", "Everything"),
]


def _ordered(qs):
    return qs.annotate(prio=Case(When(priority="urgent", then=Value(0)), When(priority="high", then=Value(1)),
                                 default=Value(2), output_field=IntegerField())).order_by("prio", "due_at")


@dashboard_required(Perm.CALL_CENTER)
def queue(request):
    view = request.GET.get("view") or "open"
    now = timezone.now()
    base = CallbackRequest.objects.select_related("assigned_to")
    open_qs = base.filter(status__in=CallbackRequest.OPEN)
    scopes = {
        "open": _ordered(open_qs),
        "mine": _ordered(open_qs.filter(assigned_to=request.user)),
        "waiting": _ordered(open_qs.filter(assigned_to__isnull=True)),
        "overdue": _ordered(open_qs.filter(due_at__lt=now)),
        "scheduled": open_qs.filter(status=S.SCHEDULED).order_by("due_at"),
        "done": base.exclude(status__in=CallbackRequest.OPEN).order_by("-completed_at", "-created_at"),
        "all": base.order_by("-created_at"),
    }
    qs = scopes.get(view, scopes["open"])
    qs, page, ctx = build_list(
        request, qs, search_fields=["full_name", "phone", "reference", "location", "message"],
        filters=[Filter("topic", "Topic", "topic", list(CallbackRequest.Topic.choices), "All topics"),
                 Filter("priority", "Priority", "priority", list(CallbackRequest.Priority.choices), "All priorities"),
                 Filter("country", "Country", "country", [("KE", "Kenya"), ("NG", "Nigeria")], "All countries")],
        order=None)
    today = timezone.localdate()
    start = timezone.make_aware(datetime.combine(today, datetime.min.time()))
    counts = {
        "open": open_qs.count(),
        "mine": open_qs.filter(assigned_to=request.user).count(),
        "waiting": open_qs.filter(assigned_to__isnull=True).count(),
        "overdue": open_qs.filter(due_at__lt=now).count(),
        "scheduled": open_qs.filter(status=S.SCHEDULED).count(),
    }
    done_today = base.filter(completed_at__gte=start, status=S.COMPLETED).count()
    ctx.update({
        "page_title": "Call desk", "crumbs": [("Call desk", None)], "view": view, "views": VIEWS, "counts": counts,
        "done_today": done_today, "open_now": hours.is_open(), "now": now,
        "search_placeholder": "Search name, phone or reference",
        "can_manage": has_perm(request.user, Perm.MANAGE_CALL_CENTER),
    })
    return render(request, "callcenter/dash/queue.html", ctx)


def _get(public_id):
    return get_object_or_404(CallbackRequest.objects.select_related("assigned_to", "enquiry"), public_id=public_id)


@dashboard_required(Perm.CALL_CENTER)
def detail(request, public_id):
    req = _get(public_id)
    can_manage = has_perm(request.user, Perm.MANAGE_CALL_CENTER)
    log_form = LogCallForm(prefix="log")
    done_form = CompleteForm(prefix="done")
    if request.method == "POST":
        action = request.POST.get("action")
        mine_or_manager = can_manage or req.assigned_to_id in (None, request.user.pk)
        if action == "take":
            if req.assigned_to_id and req.assigned_to_id != request.user.pk and not can_manage:
                messages.error(request, f"{req.assigned_to.get_full_name() or req.assigned_to} is already handling this call.")
            else:
                services.take(req, request.user, request=request)
                messages.success(request, "This call is now yours.")
            return redirect("calls:detail", public_id=req.public_id)
        if not mine_or_manager:
            raise PermissionDenied("This call is assigned to someone else.")
        if action == "log":
            log_form = LogCallForm(request.POST, prefix="log")
            if log_form.is_valid():
                d = log_form.cleaned_data
                services.log_attempt(req, request.user, result=d["result"], notes=d["notes"], minutes=d["minutes"],
                                     call_again_at=d["call_again_at"], request=request)
                req.refresh_from_db()
                if req.status == S.UNREACHABLE:
                    messages.warning(request, "No answer after several tries, so this call is now marked unreachable."
                                     + (" We've emailed the customer." if req.email else ""))
                elif req.status == S.SCHEDULED:
                    messages.info(request, f"Saved. Call again by {timezone.localtime(req.due_at):%a %d %b, %H:%M}.")
                else:
                    messages.success(request, "Call saved. When you're done, record the outcome.")
                return redirect("calls:detail", public_id=req.public_id)
        elif action == "complete":
            done_form = CompleteForm(request.POST, prefix="done")
            if done_form.is_valid():
                services.complete(req, request.user, done_form.cleaned_data["outcome"], done_form.cleaned_data["note"],
                                  request=request)
                messages.success(request, f"{req.reference} completed.")
                nxt = _ordered(CallbackRequest.objects.filter(status__in=CallbackRequest.OPEN)
                               .filter(Q(assigned_to=request.user) | Q(assigned_to__isnull=True))).first()
                return redirect("calls:detail", public_id=nxt.public_id) if nxt and request.POST.get("next") \
                    else redirect("calls:queue")
        elif action == "assign" and can_manage:
            User = get_user_model()
            uid = request.POST.get("agent")
            agent = User.objects.filter(pk=uid, is_active=True).first() if uid else None
            if agent and not has_perm(agent, Perm.CALL_CENTER):
                messages.error(request, "That person can't use the call desk.")
            else:
                services.assign(req, agent, request.user, request=request)
                messages.success(request, f"Assigned to {agent.get_full_name() or agent}." if agent else "Unassigned.")
            return redirect("calls:detail", public_id=req.public_id)
        elif action == "priority" and request.POST.get("priority") in CallbackRequest.Priority.values:
            services.set_priority(req, request.user, request.POST["priority"], request=request)
            messages.success(request, "Priority updated.")
            return redirect("calls:detail", public_id=req.public_id)
        elif action == "cancel" and req.is_open:
            services.cancel(req, request.user, request.POST.get("note", ""), request=request)
            messages.success(request, "Call-back cancelled.")
            return redirect("calls:queue")
        elif action == "reopen" and not req.is_open:
            services.reopen(req, request.user, request=request)
            messages.success(request, "Reopened.")
            return redirect("calls:detail", public_id=req.public_id)
        else:
            messages.error(request, "Please check the form.")

    greeting = f"Hello {req.full_name.split()[0]}, this is Kelhonic Power & Plumbing returning your call-back request ({req.reference})."
    attempts = req.attempts.select_related("agent")
    others = CallbackRequest.objects.exclude(pk=req.pk).filter(phone__icontains=services.normalise_phone(req.phone, req.country)[-9:]) \
        .order_by("-created_at")[:5]
    from apps.enquiries.models import Enquiry
    enquiries = Enquiry.objects.filter(phone__icontains=services.normalise_phone(req.phone, req.country)[-9:]).order_by("-created_at")[:5]
    return render(request, "callcenter/dash/detail.html", {
        "req": req, "log_form": log_form, "done_form": done_form, "attempts": attempts, "can_manage": can_manage,
        "agents": desk_agents() if can_manage else [], "wa_url": f"https://wa.me/{req.whatsapp}?text={quote(greeting)}",
        "is_mine": req.assigned_to_id == request.user.pk, "others": others, "enquiries": enquiries,
        "priorities": CallbackRequest.Priority.choices, "max_tries": 3, "danger": services.danger_in(req.message),
        "crumbs": [("Call desk", reverse("calls:queue")), (req.reference, None)],
    })


@dashboard_required(Perm.CALL_CENTER)
def inbound(request):
    """Record a call a staff member received, so every customer call is on file."""
    form = InboundCallForm(request.POST or None, initial={"priority": "normal", "country": "KE"})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        req, created = services.create_request(
            full_name=d["full_name"], phone=d["phone"], email=d.get("email", ""), country=d["country"],
            location=d.get("location", ""), topic=d["topic"], priority=d["priority"],
            message=d["result_note"], source=CallbackRequest.Source.PHONE, created_by=request.user, notify=False)
        if not req.assigned_to_id:
            req.assigned_to = request.user
            req.status = S.ASSIGNED
            req.save(update_fields=["assigned_to", "status", "updated_at"])
        CallAttempt.objects.create(request=req, agent=request.user, direction="in", result=CallAttempt.Result.ANSWERED,
                                   notes=d["result_note"], minutes=d.get("minutes"))
        if not req.first_contact_at:
            req.first_contact_at = timezone.now()
            req.save(update_fields=["first_contact_at"])
        if d.get("follow_up"):
            services.schedule(req, request.user, hours.add_working_minutes(timezone.now(), 60), request=request)
            messages.success(request, f"Call saved as {req.reference}. It's in your queue to call back.")
        else:
            services.complete(req, request.user, d["outcome"], d["result_note"], request=request)
            messages.success(request, f"Call saved as {req.reference}.")
        log_action(AuditLog.Action.CREATED, request=request, obj=req)
        return redirect("calls:detail", public_id=req.public_id)
    return render_form(request, form, title="Log a call you received", cancel_url=reverse("calls:queue"),
                       intro="For calls that came straight to your phone, so every customer call is on record.",
                       crumbs=[("Call desk", reverse("calls:queue")), ("Log a call", None)], submit_label="Save call",
                       fieldsets=[("Caller", ["full_name", "phone", "email", "country", "location"]),
                                  ("The call", ["topic", "priority", "result_note", "minutes"]),
                                  ("Result", ["outcome", "follow_up"])])


@dashboard_required(Perm.CALL_CENTER)
def new_request(request):
    """Staff add a call-back for someone (e.g. a walk-in who asked to be called)."""
    from .forms import CallbackForm
    form = CallbackForm(request.POST or None)
    form.fields.pop("consent", None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        req, created = services.create_request(
            full_name=d["full_name"], phone=d["phone"], country=d["country"], topic=d["topic"],
            preferred_time=d["preferred_time"], message=d.get("message", ""), email=d.get("email", ""),
            location=d.get("location", ""), source=CallbackRequest.Source.STAFF, created_by=request.user)
        messages.success(request, f"Call-back {req.reference} added." if created else
                         f"This number already has an open call-back ({req.reference}); the note was added to it.")
        return redirect("calls:detail", public_id=req.public_id)
    return render_form(request, form, title="Add a call-back", cancel_url=reverse("calls:queue"),
                       crumbs=[("Call desk", reverse("calls:queue")), ("Add a call-back", None)], submit_label="Add to queue",
                       fieldsets=[("Customer", ["full_name", "phone", "email", "country", "location"]),
                                  ("Request", ["topic", "preferred_time", "message"])])


def summary(period_days=30):
    """Figures for the call-center report and overview."""
    since = timezone.now() - timedelta(days=period_days)
    qs = CallbackRequest.objects.filter(created_at__gte=since)
    total = qs.count()
    reached = qs.filter(first_contact_at__isnull=False)
    wait = reached.annotate(w=ExpressionWrapper(F("first_contact_at") - F("created_at"), output_field=DurationField())) \
        .aggregate(a=Avg("w"))["a"]
    on_time = reached.filter(first_contact_at__lte=F("due_at")).count()
    by_status = dict(qs.values_list("status").annotate(n=Count("id")))
    return {
        "total": total, "completed": by_status.get(S.COMPLETED, 0), "unreachable": by_status.get(S.UNREACHABLE, 0),
        "open": sum(by_status.get(s, 0) for s in CallbackRequest.OPEN), "avg_wait_minutes": round(wait.total_seconds() / 60) if wait else None,
        "on_time_pct": round(100 * on_time / reached.count()) if reached.exists() else None,
        "by_topic": [(CallbackRequest.Topic(t).label, n) for t, n in qs.values_list("topic").annotate(n=Count("id")).order_by("-n")],
        "by_outcome": [(CallbackRequest.Outcome(o).label, n) for o, n in qs.exclude(outcome="").values_list("outcome").annotate(n=Count("id")).order_by("-n")],
        "by_agent": list(CallAttempt.objects.filter(created_at__gte=since, agent__isnull=False)
                         .values("agent__first_name", "agent__last_name", "agent__username")
                         .annotate(calls=Count("id"), answered=Count("id", filter=Q(result="answered"))).order_by("-calls")),
    }
