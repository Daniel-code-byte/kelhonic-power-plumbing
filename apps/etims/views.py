"""Dashboard pages for KRA eTIMS: settings, items and the submission log."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.dashboard.listing import Filter, build_list

from . import services
from .client import EtimsError
from .forms import ConfigForm, ItemForm
from .models import EtimsCode, EtimsConfig, EtimsItem, EtimsItemClass, EtimsSubmission


def _guard(request, fn, ok):
    try:
        r = fn()
        messages.success(request, ok(r) if callable(ok) else ok)
    except (ValidationError, EtimsError) as e:
        messages.error(request, " ".join(getattr(e, "messages", [str(e)])))


@dashboard_required(Perm.MANAGE_ETIMS)
def settings_page(request):
    cfg = EtimsConfig.load()
    form = ConfigForm(request.POST or None, instance=cfg, prefix="cfg")
    action = request.POST.get("action")
    if request.method == "POST":
        if action == "save" and form.is_valid():
            form.save()
            messages.success(request, "eTIMS settings saved.")
        elif action == "init":
            _guard(request, lambda: services.initialize_device(request.user, request),
                   lambda c: f"Device activated with KRA. CU ID {c.sdc_id or '—'}.")
        elif action == "codes":
            _guard(request, services.fetch_codes, lambda r: f"Downloaded {r[0]} codes and {r[1]} item classes from KRA.")
        elif action == "register":
            item = get_object_or_404(EtimsItem, pk=request.POST.get("item"))
            _guard(request, lambda: services.register_item(item, request.user), f"“{item.name}” registered with KRA.")
        elif action == "retry":
            _guard(request, services.retry_pending, lambda r: f"Sent {r[0]}; {r[1]} rejected.")
        if action != "save" or form.is_valid():
            return redirect("etims:settings")
    counts = {s: EtimsSubmission.objects.filter(status=s).count() for s in EtimsSubmission.Status.values}
    return render(request, "etims/settings.html", {
        "cfg": cfg, "form": form, "items": EtimsItem.objects.all(), "counts": counts,
        "classes_count": EtimsItemClass.objects.count(), "codes_count": EtimsCode.objects.count(),
        "crumbs": [("KRA eTIMS", None)]})


@dashboard_required(Perm.MANAGE_ETIMS)
def item_form(request, pk=None):
    item = get_object_or_404(EtimsItem, pk=pk) if pk else None
    form = ItemForm(request.POST or None, instance=item)
    if request.method == "POST" and form.is_valid():
        obj = form.save()
        if obj.is_default:
            EtimsItem.objects.exclude(pk=obj.pk).update(is_default=False)
        messages.success(request, "Item saved. Register it with KRA from eTIMS settings.")
        return redirect("etims:settings")
    classes = EtimsItemClass.objects.filter(level__gte=4)[:3000] if EtimsItemClass.objects.exists() else []
    return render(request, "etims/item_form.html", {
        "form": form, "item": item, "classes": classes,
        "crumbs": [("KRA eTIMS", reverse("etims:settings")), (item.name if item else "New item", None)]})


@dashboard_required(Perm.MANAGE_ETIMS, Perm.VIEW_REPORTS)
def submissions(request):
    if request.method == "POST" and has_perm(request.user, Perm.MANAGE_ETIMS):
        sub = get_object_or_404(EtimsSubmission, pk=request.POST.get("pk"))
        _guard(request, lambda: services.resend_failed(sub, request.user),
               lambda s: "Accepted by KRA." if s.status == "sent" else f"Still not accepted: {s.last_error}")
        return redirect(request.get_full_path())
    qs = EtimsSubmission.objects.select_related("invoice", "invoice__client", "refund")
    qs, page, ctx = build_list(request, qs, search_fields=["invoice__number", "invoice__client__name", "rcpt_sign"],
                               filters=[Filter("status", "Status", "status", EtimsSubmission.Status.choices, "All statuses"),
                                        Filter("kind", "Type", "kind", EtimsSubmission.Kind.choices, "Invoices and credit notes")],
                               date_field="created_at", order=["-created_at"])
    ctx.update({"page_title": "eTIMS submissions", "crumbs": [("KRA eTIMS", reverse("etims:settings")), ("Submissions", None)],
                "page_intro": "Every Kenyan tax invoice and credit note sent to KRA, with KRA's reply.",
                "search_placeholder": "Invoice number or client", "empty_icon": "receipt",
                "empty_title": "Nothing sent yet", "empty_text": "Issued Kenyan invoices appear here once eTIMS is switched on.",
                "can_manage": has_perm(request.user, Perm.MANAGE_ETIMS)})
    return render(request, "etims/submissions.html", ctx)
