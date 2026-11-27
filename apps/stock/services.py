"""Stock operations. Every change goes through move(), which locks the level row and writes the ledger."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F, Sum
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action

from .models import JobMaterial, Material, PurchaseOrder, PurchaseOrderLine, StockLevel, StockMovement, Store

ZERO = Decimal("0")


def level(material, store):
    return StockLevel.objects.filter(material=material, store=store).values_list("quantity", flat=True).first() or ZERO


@transaction.atomic
def move(material, store, qty, kind, user=None, unit_cost=None, job=None, order=None, note="", allow_negative=False):
    qty = Decimal(qty)
    if qty == 0:
        raise ValidationError("Quantity can't be zero.")
    lvl, _ = StockLevel.objects.select_for_update().get_or_create(material=material, store=store)
    new = lvl.quantity + qty
    if new < 0 and not allow_negative:
        raise ValidationError(f"Only {lvl.quantity:g} {material.unit} of {material.name} in {store.name}.")
    lvl.quantity = new
    lvl.save(update_fields=["quantity"])
    return StockMovement.objects.create(material=material, store=store, kind=kind, quantity=qty,
                                        unit_cost=material.cost_price if unit_cost is None else unit_cost,
                                        balance_after=new, job=job, order=order, note=note[:200], user=user)


def total_on_hand(material):
    return material.levels.aggregate(s=Sum("quantity"))["s"] or ZERO


@transaction.atomic
def receive(order, quantities, user=None, request=None):
    """quantities: {line_id: qty received now}. Updates average cost and the order status."""
    order = PurchaseOrder.objects.select_for_update().get(pk=order.pk)
    if order.status not in (PurchaseOrder.Status.SENT, PurchaseOrder.Status.PARTIAL, PurchaseOrder.Status.DRAFT):
        raise ValidationError("This order can't receive goods.")
    got_any = False
    for line in order.lines.select_related("material"):
        q = Decimal(quantities.get(line.pk) or 0)
        if q <= 0:
            continue
        if q > line.outstanding:
            raise ValidationError(f"{line.material.name}: only {line.outstanding:g} still to receive.")
        m = Material.objects.select_for_update().get(pk=line.material_id)
        on_hand = total_on_hand(m)
        # Moving average cost across all stores.
        if on_hand + q > 0:
            m.cost_price = ((max(on_hand, ZERO) * m.cost_price) + (q * line.unit_cost)) / (max(on_hand, ZERO) + q)
            m.cost_price = m.cost_price.quantize(Decimal("0.01"))
            m.save(update_fields=["cost_price", "updated_at"])
        move(m, order.store, q, StockMovement.Kind.RECEIVED, user, unit_cost=line.unit_cost, order=order,
             note=f"{order.number} from {order.supplier.name}")
        PurchaseOrderLine.objects.filter(pk=line.pk).update(received=F("received") + q)
        got_any = True
    if not got_any:
        raise ValidationError("Enter the quantity received for at least one line.")
    order.refresh_from_db()
    done = all(l.received >= l.quantity for l in order.lines.all())
    order.status = PurchaseOrder.Status.RECEIVED if done else PurchaseOrder.Status.PARTIAL
    order.save(update_fields=["status", "updated_at"])
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=order, details={"received": True, "status": order.status})
    return order


def send_order(order, user=None, request=None):
    if order.status != PurchaseOrder.Status.DRAFT:
        raise ValidationError("Only draft orders can be sent.")
    if not order.lines.exists():
        raise ValidationError("Add at least one line.")
    order.status, order.sent_at = PurchaseOrder.Status.SENT, timezone.now()
    order.save(update_fields=["status", "sent_at", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=order, details={"to": "sent"})
    if order.supplier.email:
        from apps.core.utils import send_templated_email
        transaction.on_commit(lambda: send_templated_email(
            f"Purchase order {order.number} from Kelhonic Power & Plumbing", "emails/purchase_order.html",
            {"order": order}, order.supplier.email))
    return order


def cancel_order(order, user=None, request=None):
    if order.status in (PurchaseOrder.Status.RECEIVED, PurchaseOrder.Status.PARTIAL):
        raise ValidationError("Goods have been received on this order; it can't be cancelled.")
    order.status = PurchaseOrder.Status.CANCELLED
    order.save(update_fields=["status", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=order, details={"to": "cancelled"})
    return order


@transaction.atomic
def issue_to_job(job, material, store, qty, user=None, request=None):
    qty = Decimal(qty)
    if qty <= 0:
        raise ValidationError("Enter a quantity.")
    if job.status in ("rejected", "cancelled", "confirmed"):
        raise ValidationError("Materials can't be added to a closed job.")
    move(material, store, -qty, StockMovement.Kind.ISSUED, user, job=job, note=job.reference)
    use = JobMaterial.objects.create(job=job, material=material, store=store, quantity=qty, unit_cost=material.cost_price,
                                     unit_price=material.sell_price, issued_by=user)
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=job,
               details={"material": material.code, "qty": str(qty), "store": store.name})
    return use


@transaction.atomic
def return_from_job(use, qty, user=None, request=None):
    qty = Decimal(qty)
    use = JobMaterial.objects.select_for_update().get(pk=use.pk)
    if qty <= 0 or qty > use.used:
        raise ValidationError(f"You can return up to {use.used:g} {use.material.unit}.")
    move(use.material, use.store, qty, StockMovement.Kind.RETURNED, user, unit_cost=use.unit_cost, job=use.job, note=use.job.reference)
    use.returned += qty
    use.save(update_fields=["returned"])
    return use


@transaction.atomic
def adjust(material, store, counted, reason, user=None, request=None):
    """Set stock to the counted quantity after a physical count."""
    counted = Decimal(counted)
    if counted < 0:
        raise ValidationError("A count can't be negative.")
    if not reason.strip():
        raise ValidationError("Say why the count changed.")
    diff = counted - level(material, store)
    if diff == 0:
        raise ValidationError("The count matches what's recorded.")
    mv = move(material, store, diff, StockMovement.Kind.ADJUSTED, user, note=reason, allow_negative=False)
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=material,
               details={"adjusted": str(diff), "store": store.name, "reason": reason[:100]})
    return mv


@transaction.atomic
def transfer(material, src, dst, qty, user=None, request=None):
    if src == dst:
        raise ValidationError("Choose two different stores.")
    qty = Decimal(qty)
    if qty <= 0:
        raise ValidationError("Enter a quantity.")
    move(material, src, -qty, StockMovement.Kind.TRANSFER_OUT, user, note=f"To {dst.name}")
    move(material, dst, qty, StockMovement.Kind.TRANSFER_IN, user, note=f"From {src.name}")


def low_stock():
    return (StockLevel.objects.select_related("material", "store", "material__preferred_supplier")
            .filter(material__is_active=True, material__reorder_level__gt=0, quantity__lte=F("material__reorder_level"))
            .order_by("store__name", "material__name"))


def default_store_for(user):
    """The store a technician draws from: their office's store, else the first active store in their country."""
    emp = getattr(user, "employee", None)
    stores = Store.objects.filter(is_active=True)
    if emp is not None:
        loc = (getattr(emp, "work_location", "") or "").lower()
        for s in stores.filter(country=emp.country):
            if s.office and s.office.town.lower() in loc:
                return s
        return stores.filter(country=emp.country).first()
    return stores.first()


def job_materials_summary(job):
    uses = list(job.materials.select_related("material", "store"))
    cost = sum((u.cost for u in uses), ZERO)
    price = sum((u.used * u.unit_price for u in uses), ZERO)
    return {"uses": uses, "cost": cost, "price": price}


def alert_low_stock():
    """Daily: tell operations about materials at or below their reorder level."""
    rows = list(low_stock()[:50])
    if not rows:
        return 0
    from apps.accounts.models import Role
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    names = ", ".join(f"{r.material.name} ({r.store.name}: {r.quantity:g})" for r in rows[:6])
    notify_roles([Role.OPERATIONS_MANAGER], category=Notification.Category.SYSTEM,
                 title=f"{len(rows)} material{'s' if len(rows) != 1 else ''} low on stock", message=names[:300],
                 link="/dashboard/stock/?low=1")
    return len(rows)
