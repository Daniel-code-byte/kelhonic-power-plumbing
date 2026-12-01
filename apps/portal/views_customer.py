"""Client portal: sign in with a phone code, My jobs (with rebooking) and Refer a friend."""
from django.contrib import messages
from django.contrib.auth import login as auth_login
from django.core.exceptions import ValidationError
from django.db.models import Q
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.cache import never_cache

from apps.core.utils import get_client_ip, is_rate_limited

from . import phone_login
from .views import portal_required


@never_cache
def phone_signin(request):
    """Step 1: phone number. Step 2: the 6-digit code."""
    if request.user.is_authenticated and getattr(request.user, "client_profile", None):
        return redirect("portal:home")
    phone = request.session.get("kp_phone_login", "")
    step = "code" if phone and request.GET.get("step") == "code" else "phone"
    ctx = {"step": step, "sent_to": request.session.get("kp_phone_sent", ""), "phone_value": request.POST.get("phone", "")}
    if request.method == "POST":
        action = request.POST.get("action") or ("verify" if request.POST.get("code") else "send")
        if action == "send":
            if is_rate_limited(request, "phone_code"):
                messages.error(request, "Too many attempts from this connection. Please wait, or call us.")
            else:
                try:
                    via, where = phone_login.request_code(request.POST.get("phone", ""), ip=get_client_ip(request) or None)
                except ValidationError as e:
                    messages.error(request, " ".join(e.messages))
                else:
                    if via == "none":
                        messages.error(request, "We can't send a code to this number yet. Sign in with your email and "
                                                "password instead, or call us and we'll send you a sign-in link.")
                    else:
                        request.session["kp_phone_login"] = phone_login.international(request.POST["phone"])
                        request.session["kp_phone_sent"] = ("by SMS to " if via == "sms" else "by email to ") + where
                        return redirect(reverse("portal:phone_signin") + "?step=code")
        elif action == "verify" and phone:
            if is_rate_limited(request, "phone_code_verify"):
                messages.error(request, "Too many attempts. Please wait a few minutes.")
            else:
                try:
                    user = phone_login.verify(phone, request.POST.get("code", ""))
                except ValidationError as e:
                    messages.error(request, " ".join(e.messages))
                    ctx["step"] = "code"
                else:
                    request.session.pop("kp_phone_login", None)
                    request.session.pop("kp_phone_sent", None)
                    auth_login(request, user, backend="apps.accounts.backends.EmailOrUsernameBackend")
                    messages.success(request, "You're signed in.")
                    return redirect("portal:jobs")
    return render(request, "portal/auth/phone.html", ctx)


def _digits(phone):
    return "".join(c for c in (phone or "") if c.isdigit())[-9:]


@portal_required
def jobs(request):
    from apps.network.dispatch import slot_text
    from apps.network.models import FieldJob, JobRequest
    from apps.network.services import job_card_token
    from apps.core.phones import filter_phone
    c = request.client
    by_phone = filter_phone(FieldJob.objects.all(), "customer_phone", c.phone).values_list("pk", flat=True)
    rows = []
    for j in (FieldJob.objects.filter(Q(client=c) | Q(pk__in=list(by_phone))).exclude(status=FieldJob.Status.REJECTED)
              .select_related("professional", "invoice", "town").order_by("-created_at")[:50]):
        rows.append({"job": j, "card": reverse("network:job_card", args=[job_card_token(j)]),
                     "invoice": j.invoice if j.invoice_id and j.invoice.client_id == c.pk else None,
                     "rebook": (reverse("network:request") + f"?rebook={j.professional.public_id}") if j.professional.is_public else ""})
    waiting = [{"req": r, "slot": slot_text(r)} for r in filter_phone(JobRequest.objects.filter(status__in=[
        JobRequest.Status.SEARCHING, JobRequest.Status.SCHEDULED]), "customer_phone", c.phone).order_by("scheduled_for", "-created_at")]
    return render(request, "portal/jobs.html", {"rows": rows, "waiting": waiting})


@portal_required
def refer(request):
    from apps.network import referrals
    from apps.network.models import CustomerCredit, JobRequest
    c = request.client
    code = referrals.code_for(c)
    link = request.build_absolute_uri(reverse("network:request") + f"?ref={code.code}")
    amount = referrals.amount_for(c.country)
    sym = c.country.currency.symbol
    text = (f"I use Kelhonic for electricians and plumbers. Use my code {code.code} for {sym} {amount:,.0f} off "
            f"your first job: {link}")
    from urllib.parse import quote
    uses = JobRequest.objects.filter(referral_code=code).order_by("-created_at")[:30]
    return render(request, "portal/refer.html", {
        "code": code, "link": link, "amount": amount, "symbol": sym, "wa_url": f"https://wa.me/?text={quote(text)}",
        "sms_url": f"sms:?body={quote(text)}", "uses": uses, "balance": referrals.credit_balance(c),
        "credits": CustomerCredit.objects.filter(client=c).select_related("currency", "used_on")[:20],
    })
