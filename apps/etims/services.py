"""
KRA eTIMS services: device activation, code downloads, item registration,
and sending tax invoices and credit notes.

How amounts are reported. Kelhonic invoices are tax-exclusive (VAT is added on
top of the lines, after an invoice-level discount). eTIMS works per line and
tax-inclusive, so each line is converted:

    line price incl. VAT  = unit price × (1 + rate)
    discount share        = invoice discount × line / subtotal, incl. VAT
    taxable amount        = qty × price − discount share
    tax                   = taxable × rate / (100 + rate)

Rounding differences are absorbed by the last line so the eTIMS totals equal
the invoice total and VAT to the cent.
"""
import logging
import re
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action

from .client import EtimsError, call
from .models import EtimsCode, EtimsConfig, EtimsItem, EtimsItemClass, EtimsSubmission

logger = logging.getLogger(__name__)
CENT = Decimal("0.01")
TAX_RATES = {"A": Decimal("0"), "B": Decimal("16"), "C": Decimal("0"), "D": Decimal("0"), "E": Decimal("8")}
PIN_RE = re.compile(r"^[AP]\d{9}[A-Z]$")


def q(v):
    return Decimal(v).quantize(CENT, rounding=ROUND_HALF_UP)


def valid_pin(pin):
    return bool(PIN_RE.match((pin or "").strip().upper()))


def applies_to(invoice):
    cfg = EtimsConfig.load()
    return cfg.is_ready and invoice.country.code == "KE"


def tax_type_for(invoice, cfg=None):
    cfg = cfg or EtimsConfig.load()
    rate = Decimal(invoice.tax_rate or 0)
    if rate == 16:
        return "B"
    if rate == 8:
        return "E"
    if rate == 0:
        return cfg.zero_rate_tax_type if cfg.zero_rate_tax_type in ("A", "C", "D") else "A"
    raise ValidationError(f"eTIMS has no tax type for a {rate}% rate. Use 16%, 8% or 0%.")


def item_for(description):
    text = (description or "").lower()
    items = list(EtimsItem.objects.exclude(item_code=""))
    for it in items:
        for kw in filter(None, (k.strip().lower() for k in it.keywords.split(","))):
            if kw in text:
                return it
    default = next((i for i in items if i.is_default), None) or (items[0] if items else None)
    if not default:
        raise ValidationError("No eTIMS items are registered yet. Open eTIMS settings and register your items first.")
    return default


# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------
def initialize_device(user=None, request=None):
    """selectInitOsdcInfo: activates the OSCU and returns the communication key (issued once by KRA)."""
    cfg = EtimsConfig.load()
    if not valid_pin(cfg.kra_pin):
        raise ValidationError("Enter a valid KRA PIN first (e.g. P051234567X).")
    if not cfg.device_serial:
        raise ValidationError("Enter the device serial number KRA issued for your OSCU.")
    data = call(cfg, "/selectInitOsdcInfo", {"dvcSrlNo": cfg.device_serial}, include_key=False)
    info = (data.get("data") or {}).get("info") or {}
    key = info.get("cmcKey")
    if not key:
        raise EtimsError("KRA did not return a communication key. It is only issued once; contact KRA eTIMS support to reset it.")
    cfg.set_cmc_key(key)
    cfg.sdc_id = str(info.get("sdcId") or info.get("sdicId") or "")[:40]
    cfg.mrc_no = str(info.get("mrcNo") or "")[:40]
    last = info.get("lastSaleInvcNo") or info.get("lastInvcNo")
    if last:
        try:
            cfg.next_invoice_no = max(cfg.next_invoice_no, int(last) + 1)
        except (TypeError, ValueError):
            pass
    cfg.initialized_at = timezone.now()
    cfg.save()
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=cfg, details={"etims": "device initialised", "sdc_id": cfg.sdc_id})
    return cfg


def fetch_codes(user=None):
    """Download KRA code tables and item classifications so staff can pick valid values."""
    cfg = EtimsConfig.load()
    data = call(cfg, "/selectCodeList", {"lastReqDt": "20200101000000"})
    n_codes = 0
    for cls in (data.get("data") or {}).get("clsList") or []:
        for d in cls.get("dtlList") or []:
            EtimsCode.objects.update_or_create(cd_cls=str(cls.get("cdCls")), cd=str(d.get("cd")), defaults={
                "cd_cls_name": (cls.get("cdClsNm") or "")[:100], "name": (d.get("cdNm") or "")[:200],
                "is_used": (d.get("useYn") or "Y") == "Y"})
            n_codes += 1
    data = call(cfg, "/selectItemClsList", {"lastReqDt": "20200101000000"})
    n_cls = 0
    for c in (data.get("data") or {}).get("itemClsList") or []:
        if (c.get("useYn") or "Y") != "Y":
            continue
        EtimsItemClass.objects.update_or_create(code=str(c.get("itemClsCd")), defaults={
            "name": (c.get("itemClsNm") or "")[:300], "tax_type": (c.get("taxTyCd") or "")[:1], "level": int(c.get("itemClsLvl") or 0)})
        n_cls += 1
    cfg.codes_fetched_at = timezone.now()
    cfg.save(update_fields=["codes_fetched_at", "updated_at"])
    return n_codes, n_cls


def _next_item_code(item, n):
    # KRA format: country (KE) + product type + packaging unit + quantity unit + 7-digit serial.
    return f"KE{item.product_type}{item.pkg_unit}{item.qty_unit}{n:07d}"


def register_item(item, user=None):
    """saveItem: register one item with KRA so invoice lines can be reported under it."""
    cfg = EtimsConfig.load()
    cls = item.item_class or cfg.default_item_class
    if not cls:
        raise ValidationError(f"Choose a KRA item class for “{item.name}” first.")
    if not item.item_code:
        n = EtimsItem.objects.exclude(item_code="").count() + 1
        item.item_code = _next_item_code(item, n)
    tax = "B"
    call(cfg, "/saveItem", {
        "itemCd": item.item_code, "itemClsCd": cls, "itemTyCd": item.product_type, "itemNm": item.name[:200],
        "itemStdNm": None, "orgnNatCd": "KE", "pkgUnitCd": item.pkg_unit, "qtyUnitCd": item.qty_unit, "taxTyCd": tax,
        "btchNo": None, "bcd": None, "dftPrc": 0, "grpPrcL1": 0, "grpPrcL2": 0, "grpPrcL3": 0, "grpPrcL4": 0, "grpPrcL5": None,
        "addInfo": None, "sftyQty": None, "isrcAplcbYn": "N", "useYn": "Y",
        "regrNm": _who(user), "regrId": _who(user), "modrNm": _who(user), "modrId": _who(user)})
    item.registered_at = timezone.now()
    item.save(update_fields=["item_code", "registered_at"])
    return item


def _who(user):
    return ((user.username if user else "system") or "system")[:20]


# ---------------------------------------------------------------------------
# Building the sale / credit note
# ---------------------------------------------------------------------------
def build_lines(invoice, scale=Decimal("1"), cfg=None):
    """Convert invoice lines to eTIMS items. `scale` < 1 builds a partial credit note."""
    cfg = cfg or EtimsConfig.load()
    tax = tax_type_for(invoice, cfg)
    rate = Decimal(invoice.tax_rate or 0) if tax in ("B", "E") else Decimal("0")
    mult = (Decimal("100") + rate) / Decimal("100")
    items = list(invoice.items.order_by("order", "pk"))
    if not items:
        raise ValidationError("The invoice has no lines.")
    subtotal = sum((i.quantity * i.unit_price for i in items), Decimal("0"))
    lines, tot_taxable, tot_tax = [], Decimal("0"), Decimal("0")
    target_total = q(invoice.total * scale)
    target_tax = q(invoice.tax_amount * scale)
    for n, it in enumerate(items, start=1):
        reg = item_for(it.description)
        qty = q(it.quantity * scale) if scale != 1 else q(it.quantity)
        if qty <= 0:
            qty = CENT
        prc = q(it.unit_price * mult)
        sply = q(qty * prc)
        share = (invoice.discount * (it.quantity * it.unit_price) / subtotal) if subtotal else Decimal("0")
        dc_amt = q(share * mult * scale)
        taxable = sply - dc_amt
        tax_amt = q(taxable * rate / (Decimal("100") + rate)) if rate else Decimal("0.00")
        lines.append({
            "itemSeq": n, "itemCd": reg.item_code, "itemClsCd": reg.item_class or cfg.default_item_class,
            "itemNm": it.description[:200], "bcd": None, "pkgUnitCd": reg.pkg_unit, "pkg": float(qty),
            "qtyUnitCd": reg.qty_unit, "qty": float(qty), "prc": float(prc), "splyAmt": float(sply),
            "dcRt": float(q(dc_amt * 100 / sply)) if sply else 0.0, "dcAmt": float(dc_amt),
            "isrccCd": None, "isrccNm": None, "isrcRt": None, "isrcAmt": None,
            "taxTyCd": tax, "taxblAmt": float(taxable), "taxAmt": float(tax_amt), "totAmt": float(taxable),
        })
        tot_taxable += taxable
        tot_tax += tax_amt
    # Make eTIMS totals match the invoice exactly.
    diff_total, diff_tax = target_total - tot_taxable, target_tax - tot_tax
    if diff_total or diff_tax:
        last = lines[-1]
        last["dcAmt"] = float(q(Decimal(str(last["dcAmt"])) - diff_total))
        last["taxblAmt"] = last["totAmt"] = float(q(Decimal(str(last["taxblAmt"])) + diff_total))
        last["taxAmt"] = float(q(Decimal(str(last["taxAmt"])) + diff_tax))
        tot_taxable, tot_tax = target_total, target_tax
    return lines, tax, rate, q(tot_taxable), q(tot_tax)


def build_payload(invoice, invc_no, kind="sale", org_invc_no=0, scale=Decimal("1"), user=None, cfg=None):
    cfg = cfg or EtimsConfig.load()
    lines, tax, rate, taxable, tax_amt = build_lines(invoice, scale, cfg)
    now = timezone.localtime()
    totals = {f"taxblAmt{t}": 0.0 for t in "ABCDE"}
    totals.update({f"taxAmt{t}": 0.0 for t in "ABCDE"})
    totals.update({f"taxRt{t}": float(TAX_RATES[t]) for t in "ABCDE"})
    totals[f"taxblAmt{tax}"] = float(taxable)
    totals[f"taxAmt{tax}"] = float(tax_amt)
    client = invoice.client
    pin = (getattr(client, "kra_pin", "") or "").strip().upper()
    paid = invoice.status == "paid"
    payload = {
        "trdInvcNo": invoice.number[:50], "invcNo": invc_no, "orgInvcNo": org_invc_no or 0,
        "custTin": pin if valid_pin(pin) else None, "custNm": (client.organisation or client.name)[:60],
        "salesTyCd": "N", "rcptTyCd": "R" if kind == "credit" else "S",
        "pmtTyCd": "01" if paid else cfg.unpaid_payment_type, "salesSttsCd": "02",
        "cfmDt": now.strftime("%Y%m%d%H%M%S"), "salesDt": (invoice.issue_date if kind == "sale" else now.date()).strftime("%Y%m%d"),
        "stockRlsDt": None, "cnclReqDt": None, "cnclDt": None,
        "rfdDt": now.strftime("%Y%m%d%H%M%S") if kind == "credit" else None,
        "rfdRsnCd": cfg.credit_note_reason if kind == "credit" else None,
        "totItemCnt": len(lines), **totals,
        "totTaxblAmt": float(taxable), "totTaxAmt": float(tax_amt), "totAmt": float(taxable),
        "prchrAcptcYn": "N", "remark": None,
        "regrId": _who(user), "regrNm": _who(user), "modrId": _who(user), "modrNm": _who(user),
        "receipt": {"custTin": pin if valid_pin(pin) else None, "custMblNo": (client.phone or "")[:20] or None,
                    "rptNo": None, "rcptPbctDt": now.strftime("%Y%m%d%H%M%S"), "trdeNm": None, "adrs": None,
                    "topMsg": "Kelhonic Power & Plumbing Solutions Ltd", "btmMsg": f"Invoice {invoice.number}", "prchrAcptcYn": "N"},
        "itemList": lines,
    }
    return payload


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------
@transaction.atomic
def _allocate_number(sub):
    if sub.invc_no:
        return sub.invc_no
    cfg = EtimsConfig.objects.select_for_update().get(pk=1)
    sub.invc_no = cfg.next_invoice_no
    cfg.next_invoice_no += 1
    cfg.save(update_fields=["next_invoice_no", "updated_at"])
    sub.save(update_fields=["invc_no"])
    return sub.invc_no


def send(sub, user=None):
    """Send (or resend) one submission. Safe to call repeatedly: an accepted one is never sent again."""
    if sub.status == EtimsSubmission.Status.SENT:
        return sub
    cfg = EtimsConfig.load()
    if not cfg.is_ready:
        sub.last_error = "eTIMS is not set up yet."
        sub.save(update_fields=["last_error"])
        return sub
    invc_no = _allocate_number(sub)
    scale = Decimal("1")
    if sub.kind == EtimsSubmission.Kind.CREDIT and sub.invoice.total:
        scale = min(Decimal("1"), sub.amount / sub.invoice.total)
    try:
        payload = build_payload(sub.invoice, invc_no, sub.kind, sub.org_invc_no or 0, scale, user, cfg)
    except ValidationError as e:
        sub.attempts += 1
        sub.status, sub.last_error = EtimsSubmission.Status.FAILED, " ".join(e.messages)[:500]
        sub.save()
        return sub
    sub.payload = payload
    sub.attempts += 1
    try:
        data = call(cfg, "/saveTrnsSalesOsdc", payload)
    except EtimsError as e:
        # Network trouble stays pending for the retry job; a KRA refusal is marked failed for a person to fix.
        sub.status = EtimsSubmission.Status.PENDING if e.code in ("network", "500", "502", "503", "504") else EtimsSubmission.Status.FAILED
        sub.last_error, sub.result_code, sub.response = str(e)[:500], e.code[:10], e.data
        sub.save()
        if sub.status == EtimsSubmission.Status.FAILED:
            _alert(sub)
        return sub
    d = data.get("data") or {}
    sub.status, sub.response, sub.result_code, sub.last_error = EtimsSubmission.Status.SENT, data, "000", ""
    sub.rcpt_no = _int(d.get("curRcptNo") or d.get("rcptNo"))
    sub.tot_rcpt_no = _int(d.get("totRcptNo"))
    sub.intrl_data = (d.get("intrlData") or "")[:200]
    sub.rcpt_sign = (d.get("rcptSign") or "")[:200]
    sub.sdc_datetime = _dt(d.get("sdcDateTime"))
    sub.sdc_id = (d.get("sdcId") or cfg.sdc_id or "")[:40]
    sub.mrc_no = (d.get("mrcNo") or cfg.mrc_no or "")[:40]
    sub.sent_at = timezone.now()
    sub.save()
    log_action(AuditLog.Action.UPDATED, user=user, obj=sub.invoice,
               details={"etims": sub.kind, "invc_no": invc_no, "rcpt_no": sub.rcpt_no})
    return sub


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _dt(v):
    try:
        return timezone.make_aware(datetime.strptime(str(v), "%Y%m%d%H%M%S"))
    except (TypeError, ValueError):
        return None


def _alert(sub):
    from apps.accounts.models import Role
    from apps.notifications.models import Notification
    from apps.notifications.services import notify_roles
    transaction.on_commit(lambda: notify_roles(
        [Role.FINANCE, Role.SUPER_ADMIN], category=Notification.Category.SYSTEM,
        title=f"KRA eTIMS rejected {sub.get_kind_display().lower()} for {sub.invoice.number}",
        message=sub.last_error[:200], link=f"/dashboard/etims/?status=failed"))


def queue_sale(invoice, user=None):
    """Called when a Kenyan invoice is issued. Creates the submission and sends it after the database commit."""
    if not applies_to(invoice):
        return None
    sub, created = EtimsSubmission.objects.get_or_create(
        invoice=invoice, kind=EtimsSubmission.Kind.SALE, defaults={"amount": invoice.total, "created_by": user})
    if created:
        transaction.on_commit(lambda: send(EtimsSubmission.objects.get(pk=sub.pk), user))
    return sub


def queue_credit_note(invoice, amount, user=None, refund=None):
    """Called when an eTIMS-reported invoice is cancelled or refunded."""
    original = EtimsSubmission.objects.filter(invoice=invoice, kind=EtimsSubmission.Kind.SALE).first()
    if not original:
        return None
    amount = q(min(Decimal(amount), invoice.total))
    if amount <= 0:
        return None
    if refund is not None and EtimsSubmission.objects.filter(refund=refund).exists():
        return None
    sub = EtimsSubmission.objects.create(invoice=invoice, refund=refund, kind=EtimsSubmission.Kind.CREDIT, amount=amount,
                                         org_invc_no=original.invc_no, created_by=user)
    if original.status == EtimsSubmission.Status.SENT:
        transaction.on_commit(lambda: send(EtimsSubmission.objects.get(pk=sub.pk), user))
    return sub


def retry_pending(limit=100):
    """Send anything waiting: queued invoices, network failures, credit notes whose original is now accepted."""
    sent = failed = 0
    for sub in EtimsSubmission.objects.filter(status=EtimsSubmission.Status.PENDING).order_by("created_at")[:limit]:
        if sub.kind == EtimsSubmission.Kind.CREDIT:
            orig = EtimsSubmission.objects.filter(invoice=sub.invoice, kind="sale").first()
            if not orig or orig.status != EtimsSubmission.Status.SENT:
                continue
            sub.org_invc_no = orig.invc_no
            sub.save(update_fields=["org_invc_no"])
        send(sub)
        sent += sub.status == EtimsSubmission.Status.SENT
        failed += sub.status == EtimsSubmission.Status.FAILED
    return sent, failed


def resend_failed(sub, user=None):
    if sub.status != EtimsSubmission.Status.FAILED:
        raise ValidationError("Only rejected submissions can be resent.")
    sub.status = EtimsSubmission.Status.PENDING
    sub.save(update_fields=["status"])
    return send(sub, user)
