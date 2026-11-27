"""Quotations, invoices, payments and expenses."""
import os
from datetime import timedelta
from decimal import Decimal

from apps.core.utils import safe_next
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import Role
from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.clients.models import Client
from apps.core.files import serve_private_file
from apps.core.models import CountryConfiguration, CurrencyConfiguration
from apps.enquiries.models import Enquiry
from apps.finance.models import Expense, Payment, PaystackTransaction, PaymentMethod
from apps.finance.services import record_payment
from apps.invoices import services as inv_svc
from apps.invoices.models import Invoice
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles
from apps.projects.services import project_from_quotation
from apps.quotations import services as q_svc
from apps.quotations.models import Quotation
from apps.reports.pdf import filename, invoice_pdf, quotation_pdf, receipt_pdf

from .forms_business import (ExpenseForm, InvoiceForm, InvoiceItemFormSet, PaymentForm, QuotationForm,
                             QuotationItemFormSet, ReasonForm)
from .forms_helpers import render_form
from .listing import Filter, build_list, csv_response

COUNTRY_FILTER = Filter("country", "Country", "country__code", lambda: CountryConfiguration.objects.values_list("code", "name"),
                        "All countries")


def pdf_response(content, name, inline=False):
    resp = HttpResponse(content, content_type="application/pdf")
    resp["Content-Disposition"] = f'{"inline" if inline else "attachment"}; filename="{name}"'
    resp["Cache-Control"] = "private, no-store"
    return resp


def _save_document_with_items(form, formset, recalc):
    """Save a quotation/invoice and its line items atomically, then recompute totals."""
    with transaction.atomic():
        obj = form.save()
        formset.instance = obj
        formset.save()
        recalc(obj)
    return obj


# ===================================================================== quotations
QUOTE_FILTERS = [Filter("status", "Status", "status", Quotation.Status.choices, "All statuses"), COUNTRY_FILTER]


def _quote_qs():
    return Quotation.objects.filter(is_archived=False).select_related("client", "currency", "prepared_by")


@dashboard_required(Perm.VIEW_QUOTATIONS)
def quotation_list(request):
    qs, page, ctx = build_list(request, _quote_qs(), search_fields=["number", "project_title", "client__name", "client__organisation"],
                               filters=QUOTE_FILTERS, date_field="issue_date")
    ctx.update({
        "page_title": "Quotations", "page_intro": "Prepare, approve and send itemised quotations in KES or NGN.",
        "export_url": reverse("dashboard:quotations_export"),
        "create_url": reverse("dashboard:quotations_create") if has_perm(request.user, Perm.MANAGE_QUOTATIONS) else "",
        "create_label": "New quotation", "search_placeholder": "Number, project or client",
        "empty_icon": "file-earmark-text", "empty_title": "No quotations yet",
        "empty_text": "Create a quotation for a client, or start one from an enquiry.", "crumbs": [("Quotations", None)],
    })
    return render(request, "dashboard/quotations/list.html", ctx)


@dashboard_required(Perm.VIEW_QUOTATIONS)
def quotation_export(request):
    qs, _, _ = build_list(request, _quote_qs(), search_fields=["number", "project_title", "client__name"],
                          filters=QUOTE_FILTERS, date_field="issue_date", per_page=100000)
    rows = [(q.number, q.issue_date, q.expiry_date, q.client.name, q.project_title, q.currency.code, q.subtotal, q.discount,
             q.tax_amount, q.grand_total, q.get_status_display(), q.prepared_by.get_full_name() if q.prepared_by else "") for q in qs]
    return csv_response("quotations", ["Number", "Issued", "Expires", "Client", "Project", "Currency", "Subtotal", "Discount",
                                       "Tax", "Total", "Status", "Prepared by"], rows)


@dashboard_required(Perm.MANAGE_QUOTATIONS)
def quotation_form(request, public_id=None):
    q = get_object_or_404(Quotation, public_id=public_id, is_archived=False) if public_id else None
    if q and not q.is_editable:
        messages.error(request, "Only draft quotations can be edited. Re-open it as a new revision first.")
        return redirect("dashboard:quotations_detail", public_id=public_id)
    initial = {}
    if not q:
        today = timezone.localdate()
        initial = {"issue_date": today, "expiry_date": today + timedelta(days=30)}
        if request.GET.get("client"):
            c = Client.objects.filter(public_id=request.GET["client"]).first()
            if c:
                initial.update(client=c.pk, country=c.country_id, currency=c.country.currency_id, tax_rate=c.country.default_tax_rate)
        if request.GET.get("enquiry"):
            e = Enquiry.objects.filter(public_id=request.GET["enquiry"]).select_related("service").first()
            if e:
                initial.update(enquiry=e.pk, service_category=e.service_id, project_location=e.project_location,
                               project_title=f"{e.service.name} — {e.project_location}"[:200], service_description=e.description)
                c = Client.objects.filter(email__iexact=e.email, is_archived=False).first()
                if c:
                    initial.update(client=c.pk, country=c.country_id, currency=c.country.currency_id,
                                   tax_rate=c.country.default_tax_rate)
    form = QuotationForm(request.POST or None, instance=q, initial=initial)
    formset = QuotationItemFormSet(request.POST or None, instance=q or Quotation(), prefix="items")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        if not q:
            form.instance.prepared_by = request.user
        obj = _save_document_with_items(form, formset, q_svc.recalculate)
        log_action(AuditLog.Action.UPDATED if q else AuditLog.Action.CREATED, request=request, obj=obj)
        messages.success(request, f"Quotation {obj.number} saved — total {obj.currency.symbol} {obj.grand_total:,.2f}.")
        return redirect("dashboard:quotations_detail", public_id=obj.public_id)
    title = f"Edit {q.number}" if q else "New quotation"
    return render(request, "dashboard/docs/document_form.html", {
        "form": form, "formset": formset, "page_title": title, "doc_kind": "quotation",
        "taxes": {str(c.pk): str(c.default_tax_rate) for c in CountryConfiguration.objects.all()},
        "country_currency": {str(c.pk): str(c.currency_id) for c in CountryConfiguration.objects.all()},
        "cancel_url": reverse("dashboard:quotations_detail", args=[q.public_id]) if q else reverse("dashboard:quotations"),
        "crumbs": [("Quotations", reverse("dashboard:quotations")), (title, None)],
    })


@dashboard_required(Perm.VIEW_QUOTATIONS)
def quotation_detail(request, public_id):
    q = get_object_or_404(Quotation.objects.select_related("client", "currency", "country", "prepared_by", "approved_by",
                                                          "service_category", "enquiry"), public_id=public_id)
    u = request.user
    S = Quotation.Status
    actions = []
    if has_perm(u, Perm.MANAGE_QUOTATIONS):
        if q.status == S.DRAFT:
            actions.append(("submit", "Submit for approval", "btn-d-primary", ""))
        if q.status == S.APPROVED:
            actions.append(("send", "Email to client", "btn-d-accent", "The PDF will be emailed to " + q.client.email + "."))
        if q.status == S.SENT:
            actions += [("accept", "Mark accepted", "btn-d-primary", ""), ("reject", "Mark rejected", "btn-outline-danger", ""),
                        ("expire", "Mark expired", "btn-d-ghost", "")]
        if q.status in (S.APPROVED, S.SENT, S.REJECTED, S.EXPIRED):
            actions.append(("reopen", "Re-open as new revision", "btn-d-ghost", "A snapshot of the current version is kept."))
    if has_perm(u, Perm.APPROVE_QUOTATIONS) and q.status == S.PENDING_APPROVAL:
        actions += [("approve", "Approve", "btn-success", ""), ("return", "Return to draft", "btn-d-ghost", "")]
    from apps.quotations import esign
    sign_ctx = esign.record_context(q)
    sign_ctx["sign_url"] = esign.sign_url(q) if q.status == "sent" else ""
    return render(request, "dashboard/quotations/detail.html", {**sign_ctx,
        "q": q, "items": q.items.all(), "revisions": q.revisions.select_related("changed_by"), "actions": actions,
        "projects": q.projects.filter(is_archived=False), "invoices": q.invoices.filter(is_archived=False),
        "can_convert": q.status == S.ACCEPTED and has_perm(u, Perm.MANAGE_PROJECTS, Perm.MANAGE_QUOTATIONS)
                       and not q.projects.filter(is_archived=False).exists(),
        "can_invoice": q.status in (S.APPROVED, S.SENT, S.ACCEPTED) and has_perm(u, Perm.MANAGE_INVOICES),
        "crumbs": [("Quotations", reverse("dashboard:quotations")), (q.number, None)],
    })


@require_POST
@dashboard_required(Perm.VIEW_QUOTATIONS)
def quotation_action(request, public_id, action):
    q = get_object_or_404(Quotation, public_id=public_id, is_archived=False)
    S = Quotation.Status
    reason = ReasonForm(request.POST).data.get("reason", "")[:300]
    mapping = {"submit": S.PENDING_APPROVAL, "approve": S.APPROVED, "return": S.DRAFT, "accept": S.ACCEPTED,
               "reject": S.REJECTED, "expire": S.EXPIRED, "reopen": S.DRAFT}
    needs = Perm.APPROVE_QUOTATIONS if action in ("approve", "return") else Perm.MANAGE_QUOTATIONS
    if not has_perm(request.user, needs):
        raise PermissionDenied
    try:
        if action == "send":
            q_svc.send_to_client(q, request.user, request)
            messages.success(request, f"{q.number} emailed to {q.client.email}.")
        elif action in mapping:
            q_svc.change_status(q, mapping[action], request.user, request=request, reason=reason)
            messages.success(request, f"{q.number} is now {q.get_status_display()}.")
        else:
            messages.error(request, "Unknown action.")
    except (ValidationError, PermissionDenied) as exc:
        messages.error(request, getattr(exc, "messages", [str(exc)])[0])
    return redirect("dashboard:quotations_detail", public_id=public_id)


@dashboard_required(Perm.VIEW_QUOTATIONS)
def quotation_pdf_view(request, public_id):
    q = get_object_or_404(Quotation, public_id=public_id)
    return pdf_response(quotation_pdf(q), filename("Quotation", q.number), inline=request.GET.get("view") == "1")


@require_POST
@dashboard_required(Perm.MANAGE_QUOTATIONS, Perm.MANAGE_PROJECTS)
def quotation_to_project(request, public_id):
    q = get_object_or_404(Quotation, public_id=public_id)
    try:
        p = project_from_quotation(q, request.user, request)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("dashboard:quotations_detail", public_id=public_id)
    messages.success(request, f"Project {p.reference} created from {q.number}.")
    return redirect("dashboard:projects_detail", public_id=p.public_id)


@require_POST
@dashboard_required(Perm.MANAGE_INVOICES)
def quotation_to_invoice(request, public_id):
    q = get_object_or_404(Quotation, public_id=public_id)
    try:
        inv = inv_svc.invoice_from_quotation(q, request.user, request=request)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("dashboard:quotations_detail", public_id=public_id)
    messages.success(request, f"Draft invoice {inv.number} created. Review it, then issue it to the client.")
    return redirect("dashboard:invoices_detail", public_id=inv.public_id)


# ===================================================================== invoices
INVOICE_FILTERS = [Filter("status", "Status", "status", Invoice.Status.choices, "All statuses"), COUNTRY_FILTER]


def _inv_qs():
    return Invoice.objects.filter(is_archived=False).select_related("client", "currency")


@dashboard_required(Perm.MANAGE_INVOICES, Perm.VIEW_FINANCIALS)
def invoice_list(request):
    qs = _inv_qs()
    if request.GET.get("outstanding") == "1":
        qs = qs.filter(status__in=[Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID, Invoice.Status.OVERDUE])
    qs, page, ctx = build_list(request, qs, search_fields=["number", "client__name", "client__organisation"],
                               filters=INVOICE_FILTERS, date_field="issue_date")
    ctx.update({
        "page_title": "Invoices", "page_intro": "Issue invoices, track balances and see payment history.",
        "export_url": reverse("dashboard:invoices_export"),
        "create_url": reverse("dashboard:invoices_create") if has_perm(request.user, Perm.MANAGE_INVOICES) else "",
        "create_label": "New invoice", "search_placeholder": "Invoice number or client", "empty_icon": "receipt",
        "empty_title": "No invoices yet", "empty_text": "Create an invoice directly or raise one from a quotation.",
        "crumbs": [("Invoices", None)],
    })
    return render(request, "dashboard/invoices/list.html", ctx)


@dashboard_required(Perm.MANAGE_INVOICES, Perm.VIEW_FINANCIALS)
def invoice_export(request):
    qs, _, _ = build_list(request, _inv_qs(), search_fields=["number", "client__name"], filters=INVOICE_FILTERS,
                          date_field="issue_date", per_page=100000)
    rows = [(i.number, i.issue_date, i.due_date, i.client.name, i.currency.code, i.subtotal, i.discount, i.tax_amount,
             i.total, i.amount_paid, i.outstanding, i.get_status_display()) for i in qs]
    return csv_response("invoices", ["Number", "Issued", "Due", "Client", "Currency", "Subtotal", "Discount", "Tax", "Total",
                                     "Paid", "Outstanding", "Status"], rows)


@dashboard_required(Perm.MANAGE_INVOICES)
def invoice_form(request, public_id=None):
    inv = get_object_or_404(Invoice, public_id=public_id, is_archived=False) if public_id else None
    if inv and inv.status != Invoice.Status.DRAFT:
        messages.error(request, "Only draft invoices can be edited.")
        return redirect("dashboard:invoices_detail", public_id=public_id)
    initial = {}
    if not inv:
        today = timezone.localdate()
        initial = {"issue_date": today, "due_date": today + timedelta(days=14)}
        c = Client.objects.filter(public_id=request.GET.get("client") or None).first() if request.GET.get("client") else None
        if c:
            initial.update(client=c.pk, country=c.country_id, currency=c.country.currency_id, tax_rate=c.country.default_tax_rate)
    form = InvoiceForm(request.POST or None, instance=inv, initial=initial)
    formset = InvoiceItemFormSet(request.POST or None, instance=inv or Invoice(), prefix="items")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        if not inv:
            form.instance.created_by = request.user
        obj = _save_document_with_items(form, formset, inv_svc.recalculate)
        log_action(AuditLog.Action.UPDATED if inv else AuditLog.Action.CREATED, request=request, obj=obj)
        messages.success(request, f"Invoice {obj.number} saved as draft.")
        return redirect("dashboard:invoices_detail", public_id=obj.public_id)
    title = f"Edit {inv.number}" if inv else "New invoice"
    return render(request, "dashboard/docs/document_form.html", {
        "form": form, "formset": formset, "page_title": title, "doc_kind": "invoice",
        "taxes": {str(c.pk): str(c.default_tax_rate) for c in CountryConfiguration.objects.all()},
        "country_currency": {str(c.pk): str(c.currency_id) for c in CountryConfiguration.objects.all()},
        "cancel_url": reverse("dashboard:invoices_detail", args=[inv.public_id]) if inv else reverse("dashboard:invoices"),
        "crumbs": [("Invoices", reverse("dashboard:invoices")), (title, None)],
    })


@dashboard_required(Perm.MANAGE_INVOICES, Perm.VIEW_FINANCIALS)
def invoice_detail(request, public_id):
    inv = get_object_or_404(Invoice.objects.select_related("client", "currency", "country", "quotation", "project"), public_id=public_id)
    pay_form = PaymentForm(initial={"amount": inv.outstanding, "payment_date": timezone.localdate()})
    return render(request, "dashboard/invoices/detail.html", {
        "inv": inv, "items": inv.items.all(), "payments": inv.payments.filter(is_archived=False).select_related("recorded_by"),
        "paystack": inv.paystack_transactions.all()[:10], "pay_form": pay_form,
        "can_manage": has_perm(request.user, Perm.MANAGE_INVOICES),
        "can_refund": has_perm(request.user, Perm.MANAGE_REFUNDS),
        "refunds": inv.refunds.select_related("requested_by", "currency"),
        "can_pay": has_perm(request.user, Perm.MANAGE_PAYMENTS) and inv.status in (
            Invoice.Status.ISSUED, Invoice.Status.PARTIALLY_PAID, Invoice.Status.OVERDUE),
        "crumbs": [("Invoices", reverse("dashboard:invoices")), (inv.number, None)],
    })


@require_POST
@dashboard_required(Perm.MANAGE_INVOICES)
def invoice_action(request, public_id, action):
    inv = get_object_or_404(Invoice, public_id=public_id, is_archived=False)
    try:
        if action == "issue":
            inv_svc.issue_invoice(inv, request.user, request)
            notify_roles([Role.FINANCE], category=Notification.Category.INVOICE, title=f"Invoice issued: {inv.number}",
                         link=reverse("dashboard:invoices_detail", args=[inv.public_id]))
            messages.success(request, f"{inv.number} issued and emailed to {inv.client.email} with a secure payment link.")
        elif action == "resend":
            if inv.status == Invoice.Status.DRAFT:
                raise ValidationError("Issue the invoice first.")
            from django.conf import settings

            from apps.core.utils import send_templated_email
            send_templated_email(f"Invoice {inv.number} from Kelhonic Power & Plumbing", "emails/invoice_issued.html",
                                 {"invoice": inv, "pay_url": settings.SITE_URL.rstrip("/") + inv_svc.pay_link(inv)},
                                 inv.client.email, attachments=[(filename("Invoice", inv.number), invoice_pdf(inv), "application/pdf")])
            messages.success(request, f"{inv.number} re-sent to {inv.client.email}.")
        elif action == "cancel":
            inv_svc.cancel_invoice(inv, request.user, request, reason=request.POST.get("reason", "")[:300])
            messages.success(request, f"{inv.number} cancelled.")
        else:
            messages.error(request, "Unknown action.")
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return redirect("dashboard:invoices_detail", public_id=public_id)


@dashboard_required(Perm.MANAGE_INVOICES, Perm.VIEW_FINANCIALS)
def invoice_pdf_view(request, public_id):
    inv = get_object_or_404(Invoice, public_id=public_id)
    return pdf_response(invoice_pdf(inv), filename("Invoice", inv.number), inline=request.GET.get("view") == "1")


# ===================================================================== payments
@require_POST
@dashboard_required(Perm.MANAGE_PAYMENTS)
def payment_record(request, public_id):
    inv = get_object_or_404(Invoice, public_id=public_id, is_archived=False)
    form = PaymentForm(request.POST)
    if form.is_valid():
        d = form.cleaned_data
        try:
            p = record_payment(invoice=inv, amount=d["amount"], method=d["method"], user=request.user,
                               payment_date=d["payment_date"], transaction_reference=d["transaction_reference"],
                               notes=d["notes"], request=request)
            messages.success(request, f"Payment {p.reference} of {inv.currency.symbol} {p.amount:,.2f} recorded. A receipt was emailed to the client.")
        except ValidationError as exc:
            messages.error(request, exc.messages[0])
        except IntegrityError:  # unique transaction reference clash
            messages.error(request, "That transaction reference has already been recorded.")
    else:
        messages.error(request, "Payment not recorded: " + "; ".join(f"{k}: {v[0]}" for k, v in form.errors.items()))
    return redirect("dashboard:invoices_detail", public_id=public_id)


@dashboard_required(Perm.MANAGE_PAYMENTS)
def payment_edit(request, public_id):
    from django import forms as dj_forms
    from apps.invoices.services import refresh_payment_status
    p = get_object_or_404(Payment.objects.select_related("invoice", "currency"), public_id=public_id)
    online = p.channel == Payment.Channel.GATEWAY
    fields = ["payer_name", "payer_email", "payer_phone", "payer_organisation", "payer_tax_pin", "notes"]
    if not online:  # Paystack-verified amounts and references cannot be changed
        fields = ["amount", "payment_date", "method", "transaction_reference"] + fields
    Form = dj_forms.modelform_factory(Payment, fields=fields, widgets={"payment_date": dj_forms.DateInput(attrs={"type": "date"}),
                                                                      "notes": dj_forms.Textarea(attrs={"rows": 3})})
    form = Form(request.POST or None, instance=p)
    for f in form.fields.values():
        f.widget.attrs.setdefault("class", "form-select" if isinstance(f.widget, dj_forms.Select) else "form-control")
    if "method" in form.fields:
        form.fields["method"].choices = [c for c in form.fields["method"].choices if c[0] != PaymentMethod.PAYSTACK]
    if request.method == "POST" and form.is_valid():
        if "amount" in form.cleaned_data and form.cleaned_data["amount"] <= 0:
            form.add_error("amount", "Amount must be more than zero.")
        else:
            try:
                form.save()
            except IntegrityError:
                form.add_error("transaction_reference", "That transaction reference has already been recorded.")
            else:
                refresh_payment_status(p.invoice)
                log_action(AuditLog.Action.UPDATED, request=request, obj=p)
                messages.success(request, f"Payment {p.reference} saved. Invoice {p.invoice.number} balance updated.")
                return redirect("dashboard:invoices_detail", public_id=p.invoice.public_id)
    return render_form(request, form, title=f"Edit payment {p.reference}",
                       cancel_url=reverse("dashboard:invoices_detail", args=[p.invoice.public_id]),
                       intro="Online (Paystack) payments: amount and reference are fixed because Paystack verified them." if online else "",
                       crumbs=[("Payments", reverse("dashboard:payments")), (p.reference, None), ("Edit", None)],
                       fieldsets=[(None, list(form.fields))], extra={"obj": p})


PAYMENT_FILTERS = [
    Filter("method", "Method", "method", Payment._meta.get_field("method").choices, "All methods"),
    Filter("currency", "Currency", "currency__code", lambda: CurrencyConfiguration.objects.values_list("code", "code"), "All currencies"),
    Filter("channel", "Channel", "channel", Payment.Channel.choices, "All channels"),
]


def _pay_qs():
    return Payment.objects.filter(is_archived=False).select_related("client", "invoice", "currency", "recorded_by")


@dashboard_required(Perm.MANAGE_PAYMENTS, Perm.VIEW_FINANCIALS)
def payment_list(request):
    qs, page, ctx = build_list(request, _pay_qs(), search_fields=["reference", "transaction_reference", "invoice__number", "client__name"],
                               filters=PAYMENT_FILTERS, date_field="payment_date")
    ctx.update({"page_title": "Payments", "export_url": reverse("dashboard:payments_export"),
                "page_intro": "Payments recorded by finance staff and online payments confirmed by Paystack.",
                "search_placeholder": "Receipt, transaction ref., invoice or client", "empty_icon": "cash-coin",
                "empty_title": "No payments yet", "empty_text": "Record a payment from an invoice, or wait for online payments.",
                "pending_online": PaystackTransaction.objects.filter(status=PaystackTransaction.Status.MISMATCH).count(),
                "crumbs": [("Payments", None)]})
    return render(request, "dashboard/payments/list.html", ctx)


@dashboard_required(Perm.MANAGE_PAYMENTS, Perm.VIEW_FINANCIALS)
def payment_export(request):
    qs, _, _ = build_list(request, _pay_qs(), search_fields=["reference", "transaction_reference", "invoice__number"],
                          filters=PAYMENT_FILTERS, date_field="payment_date", per_page=100000)
    rows = [(p.reference, p.payment_date, p.client.name, p.invoice.number, p.currency.code, p.amount, p.get_method_display(),
             p.transaction_reference, p.get_channel_display(), p.recorded_by.get_full_name() if p.recorded_by else "Paystack") for p in qs]
    return csv_response("payments", ["Receipt", "Date", "Client", "Invoice", "Currency", "Amount", "Method", "Transaction ref.",
                                     "Channel", "Recorded by"], rows)


@dashboard_required(Perm.MANAGE_PAYMENTS, Perm.VIEW_FINANCIALS)
def payment_receipt(request, public_id):
    p = get_object_or_404(Payment, public_id=public_id)
    return pdf_response(receipt_pdf(p), filename("Receipt", p.reference), inline=request.GET.get("view") == "1")


# ===================================================================== expenses
EXPENSE_FILTERS = [
    Filter("category", "Category", "category", Expense.Category.choices, "All categories"),
    Filter("approval", "Approval", "approval_status", Expense.Approval.choices, "Any approval"),
    COUNTRY_FILTER,
]


def _exp_qs():
    return Expense.objects.filter(is_archived=False).select_related("project", "currency", "recorded_by")


@dashboard_required(Perm.MANAGE_EXPENSES, Perm.APPROVE_EXPENSES, Perm.VIEW_FINANCIALS)
def expense_list(request):
    qs = _exp_qs()
    if request.GET.get("project"):
        qs = qs.filter(project__public_id=request.GET["project"])
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "description", "supplier", "project__reference"],
                               filters=EXPENSE_FILTERS, date_field="expense_date")
    ctx.update({"page_title": "Expenses", "page_intro": "Project and company expenses, with approval.",
                "export_url": reverse("dashboard:expenses_export"),
                "create_url": reverse("dashboard:expenses_create") if has_perm(request.user, Perm.MANAGE_EXPENSES) else "",
                "create_label": "Record expense", "search_placeholder": "Reference, description, supplier or project",
                "empty_icon": "wallet2", "empty_title": "No expenses recorded",
                "empty_text": "Record materials, labour, transport and other costs.",
                "can_approve": has_perm(request.user, Perm.APPROVE_EXPENSES), "crumbs": [("Expenses", None)]})
    return render(request, "dashboard/expenses/list.html", ctx)


@dashboard_required(Perm.MANAGE_EXPENSES, Perm.APPROVE_EXPENSES, Perm.VIEW_FINANCIALS)
def expense_export(request):
    qs, _, _ = build_list(request, _exp_qs(), search_fields=["reference", "description", "supplier"], filters=EXPENSE_FILTERS,
                          date_field="expense_date", per_page=100000)
    rows = [(e.reference, e.expense_date, e.get_category_display(), e.project.reference if e.project else "", e.description,
             e.supplier, e.currency.code, e.amount, e.get_payment_method_display(), e.get_approval_status_display()) for e in qs]
    return csv_response("expenses", ["Reference", "Date", "Category", "Project", "Description", "Supplier", "Currency", "Amount",
                                     "Paid by", "Approval"], rows)


@dashboard_required(Perm.MANAGE_EXPENSES)
def expense_form(request, public_id=None):
    exp = get_object_or_404(Expense, public_id=public_id, is_archived=False) if public_id else None
    if exp and exp.approval_status != Expense.Approval.PENDING:
        messages.error(request, "Approved or rejected expenses cannot be edited.")
        return redirect("dashboard:expenses")
    initial = {}
    if not exp and request.GET.get("project"):
        from apps.projects.models import Project
        p = Project.objects.filter(public_id=request.GET["project"]).first()
        if p:
            initial = {"project": p.pk, "country": p.country_id, "currency": p.country.currency_id}
    form = ExpenseForm(request.POST or None, request.FILES or None, instance=exp, initial=initial)
    if request.method == "POST" and form.is_valid():
        e = form.save(commit=False)
        if not exp:
            e.recorded_by = request.user
        e.save()
        log_action(AuditLog.Action.UPDATED if exp else AuditLog.Action.CREATED, request=request, obj=e)
        if not exp:
            notify_roles([Role.MANAGING_DIRECTOR, Role.FINANCE], category=Notification.Category.SYSTEM,
                         title=f"Expense awaiting approval: {e.currency.symbol} {e.amount:,.2f}", message=e.description,
                         link=reverse("dashboard:expenses") + "?approval=pending")
        messages.success(request, f"Expense {e.reference} saved.")
        return redirect("dashboard:expenses")
    title = f"Edit {exp.reference}" if exp else "Record expense"
    return render_form(request, form, title=title, cancel_url=reverse("dashboard:expenses"),
                       crumbs=[("Expenses", reverse("dashboard:expenses")), (title, None)],
                       fieldsets=[("Expense", ["category", "project", "description", "supplier"]),
                                  ("Amount", ["amount", "country", "currency", "expense_date", "payment_method"]),
                                  ("Receipt", ["receipt"])])


@require_POST
@dashboard_required(Perm.APPROVE_EXPENSES)
def expense_decide(request, public_id, decision):
    e = get_object_or_404(Expense, public_id=public_id, is_archived=False)
    if e.approval_status != Expense.Approval.PENDING:
        messages.error(request, "This expense has already been decided.")
    elif e.recorded_by_id == request.user.pk and not request.user.is_superuser:
        messages.error(request, "You cannot approve an expense you recorded yourself.")
    else:
        e.approval_status = Expense.Approval.APPROVED if decision == "approve" else Expense.Approval.REJECTED
        e.approved_by, e.approved_at = request.user, timezone.now()
        e.save(update_fields=["approval_status", "approved_by", "approved_at", "updated_at"])
        log_action(AuditLog.Action.APPROVED if decision == "approve" else AuditLog.Action.STATUS_CHANGED,
                   request=request, obj=e, details={"decision": e.approval_status})
        messages.success(request, f"Expense {e.reference} {e.get_approval_status_display().lower()}.")
    return redirect(safe_next(request, request.POST.get("next"), "dashboard:expenses"))


@dashboard_required(Perm.MANAGE_EXPENSES, Perm.APPROVE_EXPENSES, Perm.VIEW_FINANCIALS)
def expense_receipt(request, public_id):
    e = get_object_or_404(Expense, public_id=public_id)
    ext = os.path.splitext(e.receipt.name)[1] if e.receipt else ""
    return serve_private_file(request, e.receipt, f"{e.reference}-receipt{ext}", obj=e)


_unused = (Q, Decimal)
