"""
Client portal. Every query is scoped to request.client, so changing an ID
in the URL can never reveal another client's records (it simply 404s).
Internal notes, budgets, employee details and internal documents are never
rendered here.
"""
import json
import logging
from decimal import Decimal
from functools import wraps

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth import login as auth_login
from django.contrib.auth import logout as auth_logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.tokens import default_token_generator
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import url_has_allowed_host_and_scheme, urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt, csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_POST

from apps.accounts import lockout
from apps.accounts.models import Role
from apps.accounts.reset import ClientPasswordResetForm, email_ready
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.clients.models import Client
from apps.core.files import serve_private_file
from apps.core.utils import is_rate_limited, send_templated_email
from apps.enquiries.models import Enquiry
from apps.finance import paystack
from apps.finance.models import Payment, PaystackTransaction
from apps.invoices.models import Invoice
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles
from apps.projects.models import Project
from apps.quotations import services as q_svc
from apps.quotations.models import Quotation
from apps.reports.pdf import filename, invoice_pdf, quotation_pdf, receipt_pdf

from .forms import PortalLoginForm, ProfileForm, ReceiptDetailsForm, RegisterForm, TicketForm, TicketMessageForm
from .models import SupportTicket, TicketMessage

logger = logging.getLogger(__name__)
User = get_user_model()
CLIENT_QUOTE_STATUSES = [Quotation.Status.SENT, Quotation.Status.ACCEPTED, Quotation.Status.REJECTED, Quotation.Status.EXPIRED]
CLIENT_INVOICE_EXCLUDE = [Invoice.Status.DRAFT]


def portal_required(view):
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        u = request.user
        if not u.is_authenticated:
            return redirect(f"{reverse('portal:login')}?next={request.get_full_path()}")
        if u.user_type != User.UserType.CLIENT:
            # Staff opened the client portal: explain instead of signing them out of the dashboard.
            return render(request, "portal/auth/staff_notice.html", status=403)
        client = getattr(u, "client_profile", None)
        if client is None or client.is_archived:
            auth_logout(request)
            messages.error(request, "Your portal account is not linked to an active client record. Please contact us.")
            return redirect("portal:login")
        request.client = client
        return view(request, *args, **kwargs)

    return wrapper


def _pdf(content, name):
    resp = HttpResponse(content, content_type="application/pdf")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    resp["Cache-Control"] = "private, no-store"
    return resp


# ===================================================================== authentication
@sensitive_post_parameters("password")
@csrf_protect
@never_cache
def login_view(request):
    if request.user.is_authenticated and getattr(request.user, "client_profile", None):
        return redirect("portal:home")
    form = PortalLoginForm(request, data=request.POST or None)
    if request.method == "POST":
        username = request.POST.get("username", "")
        if lockout.is_locked(request, username):
            form = PortalLoginForm(request)
            messages.error(request, "Too many failed attempts. Try again in 15 minutes or reset your password.")
        elif form.is_valid():
            user = form.get_user()
            if user.user_type != User.UserType.CLIENT or not getattr(user, "client_profile", None):
                lockout.register_failure(request, username)
                messages.error(request, "This is the client portal. Staff should sign in at the staff dashboard.")
            else:
                lockout.reset(request, username)
                auth_login(request, user)
                nxt = request.POST.get("next", "")
                ok = nxt.startswith("/portal/") and url_has_allowed_host_and_scheme(nxt, {request.get_host()}, request.is_secure())
                return redirect(nxt if ok else "portal:home")
        else:
            lockout.register_failure(request, username)
            log_action(AuditLog.Action.LOGIN_FAILED, request=request, username=username[:150], details={"area": "portal"})
    return render(request, "portal/auth/login.html", {"form": form, "next": request.GET.get("next", "")})


@require_POST
def logout_view(request):
    auth_logout(request)
    messages.success(request, "You have been signed out.")
    return redirect("portal:login")


@never_cache
def register(request):
    form = RegisterForm(request.POST or None)
    if request.method == "POST":
        if is_rate_limited(request, "enquiry"):
            messages.error(request, "Too many attempts from your network. Please try again later.")
        elif form.is_valid():
            d = form.cleaned_data
            with transaction.atomic():
                user = User.objects.filter(email__iexact=d["email"], is_active=False, user_type=User.UserType.CLIENT).first() or User(
                    username=f"client-{d['email'][:120]}", email=d["email"], user_type=User.UserType.CLIENT)
                user.first_name = d["full_name"].split(" ")[0][:150]
                user.last_name = " ".join(d["full_name"].split(" ")[1:])[:150]
                user.phone, user.country, user.is_active = d["phone"], d["country"], False
                user.set_password(d["password1"])
                user.save()
                request.session["pending_registration"] = {
                    "full_name": d["full_name"], "organisation": d["organisation"], "phone": d["phone"], "country": d["country"].pk}
            uid = urlsafe_base64_encode(force_bytes(user.pk))
            link = reverse("portal:activate", args=[uid, default_token_generator.make_token(user)])
            # Registration details travel in the signed token payload too, in case the email opens on another device.
            payload = signing.dumps({"n": d["full_name"], "o": d["organisation"], "p": d["phone"], "c": d["country"].pk}, salt="portal-reg")
            send_templated_email("Confirm your email — Kelhonic client portal", "emails/portal_activate.html",
                                 {"name": d["full_name"], "link": f"{link}?d={payload}"}, d["email"])
            return render(request, "portal/auth/register_done.html", {"email": d["email"]})
    return render(request, "portal/auth/register.html", {"form": form})


@never_cache
def activate(request, uidb64, token):
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64)), user_type=User.UserType.CLIENT)
    except (User.DoesNotExist, ValueError, TypeError, OverflowError):
        user = None
    if user is None or not default_token_generator.check_token(user, token):
        return render(request, "portal/auth/activate_invalid.html", status=400)
    try:
        d = signing.loads(request.GET.get("d", ""), salt="portal-reg", max_age=60 * 60 * 72)
    except signing.BadSignature:
        d = {}
    with transaction.atomic():
        client = Client.objects.filter(email__iexact=user.email, is_archived=False).first()
        if client and client.portal_user_id and client.portal_user_id != user.pk:
            return render(request, "portal/auth/activate_invalid.html", {"reason": "linked"}, status=400)
        if client is None:
            from apps.core.models import CountryConfiguration
            country = CountryConfiguration.objects.filter(pk=d.get("c")).first() or user.country or CountryConfiguration.objects.first()
            client = Client.objects.create(name=d.get("n") or user.get_full_name() or user.email, organisation=d.get("o", ""),
                                           email=user.email, phone=d.get("p") or user.phone or "", country=country,
                                           category=Client.Category.BUSINESS if d.get("o") else Client.Category.INDIVIDUAL)
            notify_roles([Role.SALES], category=Notification.Category.SYSTEM, title=f"New portal registration: {client.name}",
                         link=f"/dashboard/clients/{client.public_id}/")
        client.portal_user = user
        client.save(update_fields=["portal_user", "updated_at"])
        user.is_active = True
        user.save(update_fields=["is_active"])
    auth_login(request, user, backend="apps.accounts.backends.EmailOrUsernameBackend")
    messages.success(request, "Your email is confirmed and your portal account is ready.")
    return redirect("portal:home")


class _BS:
    def get_form(self, form_class=None):
        form = super().get_form(form_class)
        for f in form.fields.values():
            f.widget.attrs.setdefault("class", "form-control")
        return form


class PasswordResetView(_BS, auth_views.PasswordResetView):
    template_name = "portal/auth/password_reset.html"
    email_template_name = "emails/portal_password_reset.txt"
    html_email_template_name = "emails/portal_password_reset.html"
    subject_template_name = "emails/portal_password_reset_subject.txt"
    success_url = reverse_lazy("portal:password_reset_done")
    form_class = ClientPasswordResetForm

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
        return super().form_valid(form)


class PasswordResetConfirmView(_BS, auth_views.PasswordResetConfirmView):
    template_name = "portal/auth/password_reset_confirm.html"
    success_url = reverse_lazy("portal:login")
    post_reset_login = False

    def form_valid(self, form):
        resp = super().form_valid(form)
        messages.success(self.request, "Your password is set. You can now sign in.")
        return resp


# ===================================================================== dashboard
@portal_required
def home(request):
    c = request.client
    invoices = c.invoices.filter(is_archived=False).exclude(status__in=CLIENT_INVOICE_EXCLUDE)
    return render(request, "portal/home.html", {
        "awaiting_quotes": c.quotations.filter(is_archived=False, status=Quotation.Status.SENT),
        "open_invoices": invoices.filter(status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID, Invoice.Status.OVERDUE]),
        "active_projects": c.projects.filter(is_archived=False).exclude(status__in=[Project.Status.COMPLETED, Project.Status.CANCELLED]),
        "open_tickets": c.support_tickets.exclude(status__in=[SupportTicket.Status.RESOLVED, SupportTicket.Status.CLOSED]).count(),
    })


@portal_required
def enquiries(request):
    c = request.client
    qs = Enquiry.objects.filter(Q(email__iexact=c.email) | Q(pk=c.source_enquiry_id), is_archived=False).select_related("service").distinct()
    return render(request, "portal/enquiries.html", {"enquiries": qs})


# ---- quotations
def _client_quote(request, public_id):
    return get_object_or_404(Quotation.objects.select_related("currency", "country", "service_category"),
                             public_id=public_id, client=request.client, is_archived=False, status__in=CLIENT_QUOTE_STATUSES)


@portal_required
def quotations(request):
    qs = request.client.quotations.filter(is_archived=False, status__in=CLIENT_QUOTE_STATUSES).select_related("currency")
    return render(request, "portal/quotations.html", {"quotations": qs})


@portal_required
def quotation_detail(request, public_id, sign_form=None):
    from apps.quotations import esign
    from apps.quotations.forms import QuoteSignForm
    q = _client_quote(request, public_id)
    form = sign_form or QuoteSignForm(initial={"signer_name": request.user.get_full_name()})
    return render(request, "portal/quotation_detail.html", {
        "q": q, "items": q.items.all(), "form": form, "today": timezone.localdate(), **esign.record_context(q)})


@portal_required
def quotation_pdf_view(request, public_id):
    q = _client_quote(request, public_id)
    return _pdf(quotation_pdf(q), filename("Quotation", q.number))


@require_POST
@portal_required
def quotation_sign(request, public_id):
    """Accept a quotation by signing it online."""
    from apps.quotations import esign
    from apps.quotations.forms import QuoteSignForm
    from apps.quotations.models import QuotationSignature
    q = _client_quote(request, public_id)
    form = QuoteSignForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        try:
            esign.sign(q, name=d["signer_name"], title=d["signer_title"], email=request.user.email,
                       png=esign.clean_signature_png(d["signature"]), agreed=d["agree"], request=request,
                       user=request.user, method=QuotationSignature.Method.PORTAL)
            messages.success(request, "Thank you. Your signed acceptance is recorded and a signed copy is on its way by email. "
                                      "Our team will contact you to schedule the work.")
            return redirect("portal:quotation_detail", public_id=public_id)
        except ValidationError as exc:
            form.add_error(None, exc.messages[0])
    return quotation_detail(request, public_id, sign_form=form)


@require_POST
@portal_required
def quotation_respond(request, public_id):
    q = _client_quote(request, public_id)
    accept = request.POST.get("decision") == "accept"
    if accept:  # acceptance now always goes through signing
        messages.info(request, "To accept, sign the quotation below.")
        return redirect(reverse("portal:quotation_detail", args=[public_id]) + "#sign")
    try:
        q_svc.client_respond(q, accept, request.user, request)
        messages.success(request, "Thank you — your acceptance has been recorded. Our team will contact you to schedule the work."
                         if accept else "Your response has been recorded. Our team may contact you to discuss alternatives.")
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return redirect("portal:quotation_detail", public_id=public_id)


# ---- projects
def _client_project(request, public_id):
    return get_object_or_404(Project.objects.select_related("category", "country"), public_id=public_id,
                             client=request.client, is_archived=False)


@portal_required
def projects(request):
    return render(request, "portal/projects.html", {"projects": request.client.projects.filter(is_archived=False).select_related("category")})


@portal_required
def project_detail(request, public_id):
    p = _client_project(request, public_id)
    return render(request, "portal/project_detail.html", {
        "p": p, "milestones": p.milestones.filter(client_visible=True),
        "updates": p.updates.filter(client_visible=True)[:30],
        "documents": p.documents.filter(client_visible=True),
        "photos": p.images.filter(kind__in=["completion", "portfolio"]),
    })


@portal_required
def project_document(request, public_id, doc_id):
    p = _client_project(request, public_id)
    d = get_object_or_404(p.documents, pk=doc_id, client_visible=True)
    return serve_private_file(request, d.file, d.original_name or d.title, obj=p)


# ---- invoices & payments
def _client_invoice(request, public_id):
    return get_object_or_404(Invoice.objects.select_related("currency", "country"), public_id=public_id, client=request.client,
                             is_archived=False, status__in=[s for s in Invoice.Status.values if s not in CLIENT_INVOICE_EXCLUDE])


@portal_required
def invoices(request):
    qs = request.client.invoices.filter(is_archived=False).exclude(status__in=CLIENT_INVOICE_EXCLUDE).select_related("currency")
    return render(request, "portal/invoices.html", {"invoices": qs})


def _can_pay_online(inv):
    return (paystack.is_configured() and inv.outstanding > 0 and inv.currency.code in settings.PAYSTACK_CURRENCIES
            and inv.status not in (Invoice.Status.DRAFT, Invoice.Status.CANCELLED))


@portal_required
def invoice_detail(request, public_id, receipt_form=None):
    inv = _client_invoice(request, public_id)
    return render(request, "portal/invoice_detail.html", {
        "inv": inv, "items": inv.items.all(), "payments": inv.payments.filter(is_archived=False),
        "receipt_form": receipt_form or ReceiptDetailsForm(initial=ReceiptDetailsForm.initial_for(inv.client)),
        "show_receipt_modal": receipt_form is not None,
        "can_pay_online": paystack.is_configured() and inv.outstanding > 0 and inv.status != Invoice.Status.CANCELLED
                          and inv.currency.code in settings.PAYSTACK_CURRENCIES,
    })


@portal_required
def invoice_pdf_view(request, public_id):
    inv = _client_invoice(request, public_id)
    return _pdf(invoice_pdf(inv), filename("Invoice", inv.number))


def _start_checkout(request, inv, form):
    """Only start Paystack checkout once the receipt details have been confirmed."""
    try:
        url = paystack.initialize_for_invoice(inv, form.cleaned_data["receipt_email"], receipt=form.receipt())
    except (ValidationError, paystack.PaystackError) as exc:
        messages.error(request, getattr(exc, "messages", [str(exc)])[0])
        return None
    return redirect(url)


@require_POST
@portal_required
def invoice_pay(request, public_id):
    inv = _client_invoice(request, public_id)
    form = ReceiptDetailsForm(request.POST)
    if not form.is_valid():
        return invoice_detail(request, public_id=public_id, receipt_form=form)
    return _start_checkout(request, inv, form) or redirect("portal:invoice_detail", public_id=public_id)


def invoice_pay_link(request, token):
    """Signed link from the invoice email: view balance and pay without signing in."""
    try:
        public_id = signing.loads(token, salt="invoice-pay", max_age=60 * 60 * 24 * 90)
    except signing.BadSignature:
        return render(request, "portal/pay_link_invalid.html", status=400)
    inv = get_object_or_404(Invoice.objects.select_related("client", "currency"), public_id=public_id, is_archived=False)
    form = ReceiptDetailsForm(request.POST or None, initial=ReceiptDetailsForm.initial_for(inv.client))
    if request.method == "POST" and form.is_valid():
        resp = _start_checkout(request, inv, form)
        if resp:
            return resp
    return render(request, "portal/pay_link.html", {
        "inv": inv, "token": token, "items": inv.items.all(), "receipt_form": form,
        "show_receipt_modal": request.method == "POST" and not form.is_valid(),
        "can_pay_online": paystack.is_configured() and inv.outstanding > 0 and inv.status not in (Invoice.Status.DRAFT, Invoice.Status.CANCELLED)
                          and inv.currency.code in settings.PAYSTACK_CURRENCIES,
    })


def paystack_callback(request):
    """Customer returns here from Paystack. We verify server-side; we never trust the query string."""
    reference = request.GET.get("reference") or request.GET.get("trxref") or ""
    txn = PaystackTransaction.objects.filter(reference=reference).select_related("invoice").first()
    if not txn:
        messages.error(request, "We couldn't find that payment. If you were charged, please contact us with your reference.")
        return redirect("portal:home" if request.user.is_authenticated else "website:home")
    try:
        txn = paystack.process_verified(paystack.verify(reference)) or txn
    except paystack.PaystackError as exc:
        messages.warning(request, f"We're confirming your payment with Paystack ({exc}). It will appear on your invoice shortly.")
    if txn.status == PaystackTransaction.Status.SUCCESS and txn.payment_id:
        from apps.finance.services import receipt_link
        messages.success(request, f"Payment received — thank you. Your detailed receipt is below and has been emailed to {txn.email}.")
        return redirect(receipt_link(txn.payment))
    elif txn.status in (PaystackTransaction.Status.FAILED, PaystackTransaction.Status.ABANDONED):
        messages.error(request, "The payment was not completed. You have not been charged; you can try again.")
    elif txn.status == PaystackTransaction.Status.MISMATCH:
        messages.warning(request, "Your payment was received but needs a quick review by our finance team. We'll be in touch.")
    if request.user.is_authenticated and getattr(request.user, "client_profile", None) == txn.client:
        return redirect("portal:invoice_detail", public_id=txn.invoice.public_id)
    from apps.invoices.services import pay_link
    return redirect(pay_link(txn.invoice))


@csrf_exempt
@require_POST
def paystack_webhook(request):
    """Server-to-server notification from Paystack. Signature verified before anything is trusted."""
    if not paystack.valid_signature(request.body, request.headers.get("X-Paystack-Signature", "")):
        logger.warning("Rejected Paystack webhook with invalid signature")
        return HttpResponseBadRequest("invalid signature")
    try:
        event = json.loads(request.body)
    except ValueError:
        return HttpResponseBadRequest("invalid json")
    if (event.get("event") or "").startswith("refund."):
        from apps.finance.refunds import apply_gateway_event
        apply_gateway_event(event["event"], event.get("data") or {})
        return HttpResponse("ok")
    if event.get("event") == "charge.success":
        data = event.get("data") or {}
        try:
            # Re-verify with the API rather than relying solely on the webhook body.
            paystack.process_verified(paystack.verify(data.get("reference", "")))
        except paystack.PaystackError:
            paystack.process_verified(data)  # signature already proves origin
    return HttpResponse("ok")


@portal_required
def payments(request):
    return render(request, "portal/payments.html", {
        "payments": Payment.objects.filter(client=request.client, is_archived=False).select_related("invoice", "currency")})


@portal_required
def payment_receipt(request, public_id):
    p = get_object_or_404(Payment, public_id=public_id, client=request.client, is_archived=False)
    return _pdf(receipt_pdf(p), filename("Receipt", p.reference))


# ---- support & profile
@portal_required
def support(request):
    form = TicketForm(request.POST or None, client=request.client)
    if request.method == "POST" and form.is_valid():
        t = form.save(commit=False)
        t.client = request.client
        t.save()
        TicketMessage.objects.create(ticket=t, author=request.user, body=form.cleaned_data["message"])
        notify_roles([Role.SALES, Role.OPERATIONS_MANAGER], category=Notification.Category.SYSTEM,
                     title=f"Support request {t.reference}: {t.subject}"[:200], message=f"From {request.client}",
                     link=f"/dashboard/support/{t.public_id}/", email=True)
        messages.success(request, f"Request {t.reference} submitted. We'll reply by email and here in the portal.")
        return redirect("portal:support_detail", public_id=t.public_id)
    return render(request, "portal/support.html", {"form": form, "tickets": request.client.support_tickets.all()})


@portal_required
def support_detail(request, public_id):
    t = get_object_or_404(SupportTicket, public_id=public_id, client=request.client)
    form = TicketMessageForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        TicketMessage.objects.create(ticket=t, author=request.user, body=form.cleaned_data["body"])
        t.status = SupportTicket.Status.OPEN
        t.save(update_fields=["status", "updated_at"])
        recipients = [t.assigned_to] if t.assigned_to else []
        from apps.notifications.services import notify_users
        if recipients:
            notify_users(recipients, category=Notification.Category.SYSTEM, title=f"Client replied on {t.reference}",
                         link=f"/dashboard/support/{t.public_id}/")
        else:
            notify_roles([Role.SALES], category=Notification.Category.SYSTEM, title=f"Client replied on {t.reference}",
                         link=f"/dashboard/support/{t.public_id}/")
        messages.success(request, "Reply sent.")
        return redirect("portal:support_detail", public_id=public_id)
    return render(request, "portal/support_detail.html", {"t": t, "thread": t.messages.all(), "form": form})


@portal_required
def profile(request):
    form = ProfileForm(request.POST or None, instance=request.client)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action(AuditLog.Action.UPDATED, request=request, obj=request.client, details={"via": "portal", "fields": form.changed_data})
        messages.success(request, "Your contact details were updated.")
        return redirect("portal:profile")
    return render(request, "portal/profile.html", {"form": form})


@never_cache
def pay_lookup(request):
    """
    Public 'Pay an invoice' page. The client proves they hold the invoice by
    giving its number AND the email it was issued to; only then are they sent
    to the signed payment page. Rate-limited, with one generic error message,
    so invoice numbers can't be discovered by guessing.
    """
    from apps.invoices.services import pay_link

    from .forms import PayLookupForm

    form = PayLookupForm(request.POST or None)
    if request.method == "POST":
        if is_rate_limited(request, "pay_lookup"):
            messages.error(request, "Too many attempts. Please wait a while, or contact us for help with your invoice.")
        elif form.is_valid():
            inv = Invoice.objects.filter(
                number__iexact=form.cleaned_data["invoice_number"], client__email__iexact=form.cleaned_data["email"],
                is_archived=False, status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID, Invoice.Status.OVERDUE,
                                               Invoice.Status.PAID],
            ).first()
            if inv:
                return redirect(pay_link(inv))
            messages.error(request, "We couldn't find an open invoice with that number and email. Check both and try again.")
    return render(request, "website/pay_invoice.html", {
        "form": form, "online": paystack.is_configured(), "crumbs": [("Pay an invoice", None)],
    })



def _payment_from_token(token):
    try:
        public_id = signing.loads(token, salt="receipt", max_age=60 * 60 * 24 * 365 * 2)
    except signing.BadSignature:
        return None
    return Payment.objects.select_related("invoice__currency", "invoice__country", "client", "currency").filter(
        public_id=public_id, is_archived=False).first()


def receipt_view(request, token):
    """Detailed on-screen receipt (signed link — works without signing in)."""
    p = _payment_from_token(token)
    if p is None:
        return render(request, "portal/pay_link_invalid.html", status=400)
    from apps.core.money import amount_in_words
    inv = p.invoice
    from apps.finance.services import receipt_breakdown
    return render(request, "portal/receipt.html", {
        "p": p, "inv": inv, "items": inv.items.all(), "token": token, "words": amount_in_words(p.amount, p.currency.code),
        **receipt_breakdown(p),
    })


def receipt_pdf_view(request, token):
    p = _payment_from_token(token)
    if p is None:
        return render(request, "portal/pay_link_invalid.html", status=400)
    return _pdf(receipt_pdf(p), filename("Receipt", p.reference))
