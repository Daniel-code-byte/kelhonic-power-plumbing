"""
Fraud and misuse rules. Each rule looks at recent records and raises a flag
once per finding (the fingerprint stops duplicates). Flags are leads for a
person to check, never automatic accusations.
"""
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Q
from django.utils import timezone

from .models import FraudFlag


def _digits(s):
    return "".join(ch for ch in (s or "") if ch.isdigit())[-9:]


def _raise(found, rule, key, severity, title, detail, link=""):
    found.append({"rule": rule, "fingerprint": f"{rule}:{key}"[:120], "severity": severity, "title": title[:200],
                  "detail": detail, "link": link})


def rule_self_dealing(found, since):
    """A technician logs a job where the 'customer' phone is their own."""
    from apps.network.models import FieldJob
    for j in FieldJob.objects.filter(created_at__gte=since).select_related("professional", "professional__employee"):
        p = j.professional
        own = {_digits(p.call_phone), _digits(p.whatsapp_phone), _digits(getattr(p.employee, "phone", ""))} - {""}
        if _digits(j.customer_phone) in own:
            _raise(found, "self_dealing", j.pk, "high", f"Job {j.reference}: customer phone is the technician's own",
                   f"{p.display_name} logged a job for a customer with their own number. Check the customer is real before paying out.",
                   f"/dashboard/network/jobs/{j.public_id}/")


def rule_direct_payment_reports(found, since):
    """Customers reporting that a technician asked to be paid directly."""
    from apps.network.models import PaymentReport
    rows = (PaymentReport.objects.filter(created_at__gte=since, professional__isnull=False)
            .values("professional_id", "professional__display_name").annotate(n=Count("id")))
    for r in rows:
        sev = "high" if r["n"] >= 2 else "medium"
        _raise(found, "direct_payment", f"{r['professional_id']}:{r['n']}", sev,
               f"{r['professional__display_name']}: {r['n']} report{'s' if r['n'] != 1 else ''} of asking for direct payment",
               "Customers said this technician asked to be paid outside Kelhonic. Review the reports and the technician's jobs.",
               "/dashboard/network/integrity/")


def rule_repeat_customer_phone(found, since):
    """The same customer phone on many jobs in a week, often a sign of made-up jobs."""
    from apps.network.models import FieldJob
    week = timezone.now() - timedelta(days=7)
    counts = {}
    for j in FieldJob.objects.filter(created_at__gte=max(since, week)).only("customer_phone"):
        k = _digits(j.customer_phone)
        if k:
            counts[k] = counts.get(k, 0) + 1
    for phone, n in counts.items():
        if n >= 4:
            _raise(found, "repeat_phone", f"{phone}:{timezone.localdate():%G%V}", "medium",
                   f"One customer phone on {n} jobs this week (…{phone[-4:]})",
                   "Check these are genuine separate jobs and not one job split up, or invented customers.",
                   f"/dashboard/network/jobs/?q={phone[-6:]}")


def rule_disputed_payout(found, since):
    """A payout waiting on a job the customer disputed."""
    from apps.network.models import Payout
    for p in Payout.objects.filter(status="pending", job__disputed_at__isnull=False).select_related("job", "professional"):
        _raise(found, "disputed_payout", p.pk, "high", f"Payout {p.reference} on a disputed job",
               f"The customer reported a problem with {p.job.reference}. Resolve it before paying {p.professional.display_name}.",
               f"/dashboard/network/jobs/{p.job.public_id}/")


def rule_refund_by_recorder(found, since):
    """The person who recorded a manual payment also asked to refund it."""
    from apps.finance.models import Refund
    for r in Refund.objects.filter(created_at__gte=since, method="manual").select_related("payment"):
        if r.payment.recorded_by_id and r.payment.recorded_by_id == r.requested_by_id:
            _raise(found, "refund_recorder", r.pk, "medium", f"Refund {r.reference} requested by the person who recorded the payment",
                   "Normal for honest corrections, but confirm with the customer that the original payment and the refund are both real.",
                   f"/dashboard/refunds/{r.public_id}/")


def rule_failed_logins(found, since):
    """Many failed sign-ins from one network address."""
    from apps.audit.models import AuditLog
    day = timezone.now() - timedelta(hours=24)
    rows = (AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED, timestamp__gte=day).exclude(ip_address=None)
            .values("ip_address").annotate(n=Count("id"), users=Count("username", distinct=True)).filter(n__gte=10))
    for r in rows:
        _raise(found, "failed_logins", f"{r['ip_address']}:{timezone.localdate()}", "high" if r["users"] > 3 else "medium",
               f"{r['n']} failed sign-ins from {r['ip_address']} in 24 hours",
               f"Tried {r['users']} different username{'s' if r['users'] != 1 else ''}. Accounts lock automatically; consider blocking the address.",
               f"/dashboard/audit-logs/?action=login_failed")


def rule_big_discounts(found, since):
    """Invoices issued with a discount above 30% of the subtotal."""
    from apps.invoices.models import Invoice
    for inv in Invoice.objects.filter(issued_at__gte=since, discount__gt=0).exclude(status__in=["draft", "cancelled"]).select_related("created_by"):
        gross = inv.subtotal + inv.discount
        if gross > 0 and inv.discount / gross > Decimal("0.30"):
            who = inv.created_by.get_full_name() or inv.created_by.username if inv.created_by else "unknown"
            _raise(found, "big_discount", inv.pk, "low", f"Invoice {inv.number} has a {round(inv.discount * 100 / gross)}% discount",
                   f"Created by {who}. Check the discount was approved.", f"/dashboard/invoices/{inv.public_id}/")


def rule_paystack_mismatch(found, since):
    from apps.finance.models import PaystackTransaction
    for t in PaystackTransaction.objects.filter(created_at__gte=since, status="mismatch").select_related("invoice"):
        _raise(found, "paystack_mismatch", t.pk, "high", f"Online payment {t.reference} didn't match the invoice",
               "Amount, currency or balance didn't match. See payment reconciliation.", "/dashboard/payments/reconciliation/")


def rule_payment_edits(found, since):
    """Payments changed after they were recorded."""
    from apps.audit.models import AuditLog
    for e in AuditLog.objects.filter(action=AuditLog.Action.UPDATED, object_type__iexact="payment", timestamp__gte=since):
        _raise(found, "payment_edit", e.pk, "low", f"Payment edited after recording: {e.object_repr}",
               f"Changed by {e.username or 'unknown'} on {timezone.localtime(e.timestamp):%d %b %Y %H:%M}.", "/dashboard/audit-logs/?action=updated")


def rule_far_checkin(found, since):
    """Check-ins recorded far from the job site, or repeatedly without a location."""
    from apps.network.models import FieldJob
    for j in FieldJob.objects.filter(arrived_at__gte=since, arrival_method="gps").select_related("professional", "town"):
        if j.arrival_ok is False:
            _raise(found, "far_checkin", j.pk, "medium", f"Job {j.reference}: check-in {j.arrival_distance_km} km from the site",
                   f"{j.professional.display_name} checked in away from the site. Confirm with the customer that the visit happened.",
                   f"/dashboard/network/jobs/{j.public_id}/")
    rows = (FieldJob.objects.filter(arrived_at__gte=since, arrival_method="none").values("professional_id", "professional__display_name")
            .annotate(n=Count("id")).filter(n__gte=3))
    for r in rows:
        _raise(found, "no_location", f"{r['professional_id']}:{r['n']}", "low",
               f"{r['professional__display_name']}: {r['n']} check-ins without a location",
               "Their phone didn't share a location several times. It may be a phone setting; worth a quick word.",
               "/dashboard/network/performance/")


RULES = [rule_far_checkin, rule_self_dealing, rule_direct_payment_reports, rule_repeat_customer_phone, rule_disputed_payout,
         rule_refund_by_recorder, rule_failed_logins, rule_big_discounts, rule_paystack_mismatch, rule_payment_edits]


def scan(days=30, notify=True):
    """Run every rule and store new findings. Returns the list of newly created flags."""
    since = timezone.now() - timedelta(days=days)
    found = []
    for rule in RULES:
        try:
            rule(found, since)
        except Exception:  # noqa: BLE001  one broken rule must not stop the others
            import logging
            logging.getLogger(__name__).exception("Fraud rule %s failed", rule.__name__)
    existing = set(FraudFlag.objects.filter(fingerprint__in=[f["fingerprint"] for f in found]).values_list("fingerprint", flat=True))
    new = [FraudFlag.objects.create(**f) for f in found if f["fingerprint"] not in existing]
    high = [f for f in new if f.severity == "high"]
    if notify and high:
        from apps.accounts.models import Role
        from apps.notifications.models import Notification
        from apps.notifications.services import notify_roles
        notify_roles([Role.MANAGING_DIRECTOR, Role.SUPER_ADMIN], category=Notification.Category.SYSTEM,
                     title=f"{len(high)} high-risk security alert{'s' if len(high) != 1 else ''}",
                     message="; ".join(f.title for f in high[:4]), link="/dashboard/security/alerts/", email=True)
    return new
