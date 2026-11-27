"""Dashboard: refunds (two-person approval) and payment reconciliation."""
from decimal import Decimal, InvalidOperation

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.core.forms import BootstrapFormMixin
from apps.dashboard.listing import Filter, build_list

from . import refunds as svc
from .models import Payment, Refund


class RefundForm(BootstrapFormMixin, forms.Form):
    amount = forms.DecimalField(label="Amount to refund", max_digits=16, decimal_places=2, min_value=Decimal("0.01"))
    method = forms.ChoiceField(label="How the money goes back", choices=Refund.Method.choices)
    reason = forms.CharField(label="Reason", widget=forms.Textarea(attrs={"rows": 3}), max_length=2000,
                             help_text="e.g. job cancelled before work started, customer overcharged, paid twice")
    cancel_invoice = forms.BooleanField(label="Cancel the invoice once nothing is left paid on it", required=False)

    def __init__(self, *a, payment=None, **k):
        super().__init__(*a, **k)
        if payment and not svc._is_paystack(payment):
            self.fields["method"].choices = [(Refund.Method.MANUAL, Refund.Method.MANUAL.label)]


@dashboard_required(Perm.MANAGE_REFUNDS)
def refund_list(request):
    qs = Refund.objects.select_related("invoice", "invoice__client", "payment", "currency", "requested_by", "approved_by")
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "invoice__number", "payment__reference", "invoice__client__name"],
                               filters=[Filter("status", "Status", "status", Refund.Status.choices, "All statuses"),
                                        Filter("method", "Method", "method", Refund.Method.choices, "All methods")],
                               date_field="created_at", order=["-created_at"])
    waiting = Refund.objects.filter(status=Refund.Status.REQUESTED).exclude(requested_by=request.user).count()
    ctx.update({"page_title": "Refunds", "waiting_for_me": waiting,
                "page_intro": "Every refund needs a second person to approve it. Start a refund from the payment's invoice.",
                "search_placeholder": "Refund, invoice, receipt or client", "empty_icon": "arrow-return-left",
                "empty_title": "No refunds", "empty_text": "Refunds you request from an invoice's payment history appear here.",
                "crumbs": [("Refunds", None)]})
    return render(request, "dashboard/refunds/list.html", ctx)


@dashboard_required(Perm.MANAGE_REFUNDS)
def refund_new(request, public_id):
    payment = get_object_or_404(Payment.objects.select_related("invoice", "invoice__client", "currency"), public_id=public_id,
                                is_archived=False)
    left = svc.refundable(payment)
    form = RefundForm(request.POST or None, payment=payment, initial={"amount": left})
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            refund = svc.request_refund(payment=payment, amount=d["amount"], reason=d["reason"], user=request.user,
                                        method=d["method"], cancel_invoice=d["cancel_invoice"], request=request)
            messages.success(request, f"Refund {refund.reference} requested. Another finance user must approve it.")
            return redirect("money:refund", public_id=refund.public_id)
        except ValidationError as e:
            form.add_error(None, " ".join(e.messages))
    return render(request, "dashboard/refunds/new.html", {
        "payment": payment, "left": left, "form": form, "earlier": payment.refunds.select_related("requested_by"),
        "crumbs": [("Invoices", reverse("dashboard:invoices")), (payment.invoice.number, reverse("dashboard:invoices_detail", args=[payment.invoice.public_id])),
                   ("Refund", None)]})


@dashboard_required(Perm.MANAGE_REFUNDS)
def refund_detail(request, public_id):
    refund = get_object_or_404(Refund.objects.select_related("payment", "invoice", "invoice__client", "currency", "requested_by", "approved_by"),
                               public_id=public_id)
    if request.method == "POST":
        action = request.POST.get("action")
        try:
            if action == "approve":
                svc.approve_refund(refund, request.user, request=request)
                refund.refresh_from_db()
                if refund.status == Refund.Status.FAILED:
                    messages.error(request, f"Paystack refused the refund: {refund.note}")
                else:
                    messages.success(request, {"processing": "Approved and sent to Paystack. It completes when Paystack confirms.",
                                               "approved": "Approved. Pay the customer back, then record the reference here.",
                                               "completed": "Refunded."}.get(refund.status, "Approved."))
            elif action == "reject":
                svc.reject_refund(refund, request.user, request.POST.get("note", ""), request=request)
                messages.success(request, "Refund rejected.")
            elif action == "paid":
                svc.mark_manual_paid(refund, request.user, request.POST.get("transaction_reference", ""), request=request)
                messages.success(request, "Refund recorded. The invoice balance has been updated.")
            elif action == "recheck":
                svc.recheck_refund(refund)
                messages.info(request, "Checked with Paystack.")
        except ValidationError as e:
            messages.error(request, " ".join(e.messages))
        except Exception as e:  # noqa: BLE001  (Paystack unreachable)
            messages.error(request, str(e))
        return redirect("money:refund", public_id=refund.public_id)
    return render(request, "dashboard/refunds/detail.html", {
        "refund": refund, "can_decide": refund.status == Refund.Status.REQUESTED and refund.requested_by_id != request.user.pk,
        "crumbs": [("Refunds", reverse("money:refunds")), (refund.reference, None)]})


@dashboard_required(Perm.MANAGE_REFUNDS, Perm.MANAGE_PAYMENTS)
def reconciliation(request):
    if request.method == "POST" and request.POST.get("action") == "recheck":
        try:
            r = svc.recheck_stale_checkouts()
            messages.success(request, f"Checked {r['checked']} checkout{'s' if r['checked'] != 1 else ''} with Paystack; "
                                      f"{r['recovered']} payment{'s' if r['recovered'] != 1 else ''} recovered.")
        except Exception as e:  # noqa: BLE001
            messages.error(request, f"Couldn't reach Paystack: {e}")
        return redirect("money:reconciliation")
    try:
        days = max(7, min(365, int(request.GET.get("days", 60))))
    except ValueError:
        days = 60
    items = svc.reconciliation(days)
    return render(request, "dashboard/refunds/reconciliation.html", {
        "items": items, "days": days, "day_options": [30, 60, 90, 180, 365], "bad": sum(1 for i in items if i["severity"] == "bad"),
        "crumbs": [("Payment reconciliation", None)]})
