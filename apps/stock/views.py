"""Dashboard pages: stock list, materials, suppliers, purchase orders, materials on jobs."""
from decimal import Decimal

from apps.core.utils import safe_next
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.dashboard.forms_helpers import render_form
from apps.dashboard.listing import Filter, build_list
from apps.network.models import FieldJob

from . import services
from .forms import AdjustForm, IssueForm, MaterialForm, OrderForm, OrderLineFormSet, SupplierForm, TransferForm
from .models import JobMaterial, Material, PurchaseOrder, StockMovement, Store, Supplier


def _err(request, e):
    messages.error(request, " ".join(getattr(e, "messages", [str(e)])))


@dashboard_required(Perm.VIEW_STOCK, Perm.MANAGE_STOCK)
def stock_list(request):
    stores = list(Store.objects.filter(is_active=True))
    qs = Material.objects.filter(is_active=True).select_related("currency", "preferred_supplier").prefetch_related("levels")
    if request.GET.get("low"):
        low_ids = services.low_stock().values_list("material_id", flat=True)
        qs = qs.filter(pk__in=list(low_ids))
    qs, page, ctx = build_list(request, qs, search_fields=["code", "name"],
                               filters=[Filter("category", "Category", "category", Material.Category.choices, "All categories")],
                               order=["name"])
    rows = []
    for m in page:
        by_store = {l.store_id: l for l in m.levels.all()}
        cells = [by_store.get(s.pk) for s in stores]
        total = sum((l.quantity for l in m.levels.all()), Decimal("0"))
        rows.append({"m": m, "cells": cells, "total": total, "value": total * m.cost_price,
                     "low": any(c and c.is_low for c in cells) or (m.reorder_level > 0 and not cells)})
    value = {}
    for m in Material.objects.filter(is_active=True).select_related("currency").annotate(q=Sum("levels__quantity")):
        value[m.currency.code] = value.get(m.currency.code, Decimal("0")) + (m.q or 0) * m.cost_price
    ctx.update({"page_title": "Stock", "stores": stores, "rows": rows, "value": value, "low_count": services.low_stock().count(),
                "can_manage": has_perm(request.user, Perm.MANAGE_STOCK), "crumbs": [("Stock", None)],
                "search_placeholder": "Code or name", "empty_icon": "box-seam", "empty_title": "No materials yet",
                "empty_text": "Add the materials you keep in stock, with an opening quantity for each store."})
    return render(request, "stock/list.html", ctx)


@dashboard_required(Perm.MANAGE_STOCK)
def material_form(request, public_id=None):
    m = get_object_or_404(Material, public_id=public_id) if public_id else None
    form = MaterialForm(request.POST or None, instance=m)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            obj = form.save()
            q = form.cleaned_data.get("opening_qty")
            if q:
                services.move(obj, form.cleaned_data["opening_store"], q, StockMovement.Kind.OPENING, request.user, note="Opening stock")
        messages.success(request, f"{obj.name} saved.")
        return redirect("stock:material", public_id=obj.public_id)
    return render_form(request, form, title=m.name if m else "New material", cancel_url=reverse("stock:list"),
                       fieldsets=[("Material", ["code", "name", "category", "unit", "is_active"]),
                                  ("Prices", ["currency", "cost_price", "sell_price"]),
                                  ("Reordering", ["reorder_level", "preferred_supplier"])] +
                                 ([("Opening stock", ["opening_store", "opening_qty"])] if not m else []),
                       crumbs=[("Stock", reverse("stock:list")), (m.name if m else "New material", None)])


@dashboard_required(Perm.VIEW_STOCK, Perm.MANAGE_STOCK)
def material_detail(request, public_id):
    m = get_object_or_404(Material.objects.select_related("currency", "preferred_supplier"), public_id=public_id)
    can = has_perm(request.user, Perm.MANAGE_STOCK)
    adjust_form, transfer_form = AdjustForm(prefix="adj"), TransferForm(prefix="tr")
    if request.method == "POST":
        if not can:
            raise PermissionDenied
        action = request.POST.get("action")
        try:
            if action == "adjust":
                adjust_form = AdjustForm(request.POST, prefix="adj")
                if adjust_form.is_valid():
                    d = adjust_form.cleaned_data
                    services.adjust(m, d["store"], d["counted"], d["reason"], request.user, request)
                    messages.success(request, "Stock count saved.")
                    return redirect(request.path)
            elif action == "transfer":
                transfer_form = TransferForm(request.POST, prefix="tr")
                if transfer_form.is_valid():
                    d = transfer_form.cleaned_data
                    services.transfer(m, d["src"], d["dst"], d["quantity"], request.user, request)
                    messages.success(request, "Transfer recorded.")
                    return redirect(request.path)
        except ValidationError as e:
            _err(request, e)
    levels = list(m.levels.select_related("store"))
    return render(request, "stock/material.html", {
        "m": m, "levels": levels, "total": sum((l.quantity for l in levels), Decimal("0")),
        "movements": m.movements.select_related("store", "job", "order", "user")[:60],
        "adjust_form": adjust_form, "transfer_form": transfer_form, "can_manage": can,
        "crumbs": [("Stock", reverse("stock:list")), (m.name, None)]})


@dashboard_required(Perm.VIEW_STOCK, Perm.MANAGE_STOCK)
def supplier_list(request):
    qs, page, ctx = build_list(request, Supplier.objects.all(), search_fields=["name", "contact_person", "phone", "email"], order=["name"])
    ctx.update({"page_title": "Suppliers", "crumbs": [("Stock", reverse("stock:list")), ("Suppliers", None)],
                "create_url": reverse("stock:supplier_new") if has_perm(request.user, Perm.MANAGE_STOCK) else "",
                "create_label": "Add supplier", "search_placeholder": "Name, contact or phone", "empty_icon": "truck",
                "empty_title": "No suppliers yet", "empty_text": "Add the businesses you buy materials from."})
    return render(request, "stock/suppliers.html", ctx)


@dashboard_required(Perm.MANAGE_STOCK)
def supplier_form(request, pk=None):
    s = get_object_or_404(Supplier, pk=pk) if pk else None
    form = SupplierForm(request.POST or None, instance=s)
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Supplier saved.")
        return redirect("stock:suppliers")
    return render_form(request, form, title=s.name if s else "New supplier", cancel_url=reverse("stock:suppliers"),
                       fieldsets=[("Supplier", ["name", "contact_person", "phone", "email", "kra_pin"]), ("More", ["address", "notes", "is_active"])],
                       crumbs=[("Suppliers", reverse("stock:suppliers")), (s.name if s else "New supplier", None)])


@dashboard_required(Perm.VIEW_STOCK, Perm.MANAGE_STOCK)
def order_list(request):
    qs = PurchaseOrder.objects.select_related("supplier", "store", "currency").prefetch_related("lines")
    qs, page, ctx = build_list(request, qs, search_fields=["number", "supplier__name"],
                               filters=[Filter("status", "Status", "status", PurchaseOrder.Status.choices, "All statuses")],
                               date_field="created_at", order=["-created_at"])
    ctx.update({"page_title": "Purchase orders", "crumbs": [("Stock", reverse("stock:list")), ("Purchase orders", None)],
                "create_url": reverse("stock:order_new") if has_perm(request.user, Perm.MANAGE_STOCK) else "",
                "create_label": "New order", "search_placeholder": "Order number or supplier", "empty_icon": "cart",
                "empty_title": "No purchase orders", "empty_text": "Create an order, send it to the supplier, then receive the goods into a store."})
    return render(request, "stock/orders.html", ctx)


@dashboard_required(Perm.MANAGE_STOCK)
def order_form(request, public_id=None):
    order = get_object_or_404(PurchaseOrder, public_id=public_id) if public_id else None
    if order and order.status != PurchaseOrder.Status.DRAFT:
        messages.info(request, "Only draft orders can be edited.")
        return redirect("stock:order", public_id=order.public_id)
    initial = {}
    if not order and request.GET.get("material"):
        m = Material.objects.filter(public_id=request.GET["material"]).first()
        if m:
            initial = {"supplier": m.preferred_supplier_id, "currency": m.currency_id}
    form = OrderForm(request.POST or None, instance=order, initial=initial)
    lines = OrderLineFormSet(request.POST or None, instance=order or PurchaseOrder(), prefix="lines")
    if request.method == "POST" and form.is_valid() and lines.is_valid():
        with transaction.atomic():
            obj = form.save(commit=False)
            if not obj.pk:
                obj.created_by = request.user
            obj.save()
            lines.instance = obj
            lines.save()
        messages.success(request, f"Order {obj.number} saved as a draft.")
        return redirect("stock:order", public_id=obj.public_id)
    return render(request, "stock/order_form.html", {
        "form": form, "lines": lines, "order": order,
        "crumbs": [("Purchase orders", reverse("stock:orders")), (order.number if order else "New order", None)]})


@dashboard_required(Perm.VIEW_STOCK, Perm.MANAGE_STOCK)
def order_detail(request, public_id):
    order = get_object_or_404(PurchaseOrder.objects.select_related("supplier", "store", "currency", "created_by"), public_id=public_id)
    can = has_perm(request.user, Perm.MANAGE_STOCK)
    if request.method == "POST":
        if not can:
            raise PermissionDenied
        action = request.POST.get("action")
        try:
            if action == "send":
                services.send_order(order, request.user, request)
                messages.success(request, "Marked as sent." + (" Emailed to the supplier." if order.supplier.email else ""))
            elif action == "receive":
                qty = {}
                for line in order.lines.all():
                    raw = request.POST.get(f"rcv-{line.pk}", "").strip()
                    if raw:
                        try:
                            qty[line.pk] = Decimal(raw)
                        except Exception:  # noqa: BLE001
                            raise ValidationError("Quantities must be numbers.")
                services.receive(order, qty, request.user, request)
                messages.success(request, f"Goods received into {order.store.name}.")
            elif action == "cancel":
                services.cancel_order(order, request.user, request)
                messages.success(request, "Order cancelled.")
        except ValidationError as e:
            _err(request, e)
        return redirect("stock:order", public_id=order.public_id)
    return render(request, "stock/order.html", {
        "order": order, "lines": order.lines.select_related("material"), "can_manage": can,
        "print": request.GET.get("print") == "1",
        "crumbs": [("Purchase orders", reverse("stock:orders")), (order.number, None)]})


@dashboard_required(Perm.MANAGE_STOCK, Perm.MANAGE_NETWORK, Perm.FIELD_WORK)
@require_POST
def job_materials(request, public_id):
    """Add or return materials on a field job (office staff, or the job's own technician)."""
    job = get_object_or_404(FieldJob.objects.select_related("professional"), public_id=public_id)
    office = has_perm(request.user, Perm.MANAGE_STOCK) or has_perm(request.user, Perm.MANAGE_NETWORK)
    own = getattr(job.professional.employee, "user_id", None) == request.user.pk if job.professional.employee_id else False
    if not (office or own):
        raise PermissionDenied
    back = safe_next(request, request.POST.get("next"), reverse("netdash:job", args=[job.public_id]))
    try:
        if request.POST.get("action") == "return":
            use = get_object_or_404(JobMaterial, pk=request.POST.get("use"), job=job)
            services.return_from_job(use, request.POST.get("quantity") or 0, request.user, request)
            messages.success(request, "Returned to stock.")
        else:
            form = IssueForm(request.POST)
            if form.is_valid():
                d = form.cleaned_data
                services.issue_to_job(job, d["material"], d["store"], d["quantity"], request.user, request)
                messages.success(request, f"{d['quantity']:g} {d['material'].unit} of {d['material'].name} recorded on {job.reference}.")
            else:
                messages.error(request, "Choose a material, store and quantity.")
    except ValidationError as e:
        _err(request, e)
    return redirect(back)
