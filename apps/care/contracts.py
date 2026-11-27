"""
Commercial maintenance contracts: activation, routine visits per site, call-outs
with a response deadline, and invoicing every billing period.
"""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action

from .models import ContractInvoice, ContractSite, ServiceContract, add_months


def _interval_months(contract):
    return max(1, round(12 / contract.visits_per_year)) if contract.visits_per_year else None


@transaction.atomic
def activate(contract, user=None, request=None):
    if contract.status not in (ServiceContract.Status.DRAFT, ServiceContract.Status.SUSPENDED):
        raise ValidationError("Only draft or suspended contracts can be activated.")
    if not contract.sites.filter(is_active=True).exists():
        raise ValidationError("Add at least one site first.")
    if contract.end_date <= contract.start_date:
        raise ValidationError("The end date must be after the start date.")
    today = timezone.localdate()
    if contract.status == ServiceContract.Status.DRAFT:
        contract.next_bill_on = max(contract.start_date, today)
        for site in contract.sites.filter(is_active=True, next_visit_on__isnull=True):
            site.next_visit_on = max(contract.start_date, today)
            site.save(update_fields=["next_visit_on"])
    contract.status = ServiceContract.Status.ACTIVE
    contract.save(update_fields=["status", "next_bill_on", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=contract, details={"to": "active"})
    return contract


def set_status(contract, status, user=None, request=None):
    if status not in (ServiceContract.Status.SUSPENDED, ServiceContract.Status.ENDED):
        raise ValidationError("Unknown status.")
    contract.status = status
    contract.save(update_fields=["status", "updated_at"])
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=contract, details={"to": status})
    return contract


def _dispatch(site, user, *, source, when, description, response_due=None, request=None):
    from apps.network import services as net
    from apps.network.models import FieldJob
    c = site.contract
    pro = site.technician
    if not pro or not pro.is_approved:
        raise ValidationError(f"Choose a verified technician for {site.name} (or for the whole contract) first.")
    trade = "plumbing" if c.trade == "plumbing" else "electrical"
    job = net.dispatch_job(
        professional=pro, user=user, customer_name=f"{c.client.organisation or c.client.name} — {site.name}",
        customer_phone=site.contact_phone or c.client.phone, customer_email=c.client.email, town=site.town,
        location_detail=site.address, service_type=trade, scheduled_for=when, source=source, description=description,
        office_note=f"Contract {c.reference}: covered by the contract. Don't charge the customer; quote any extra work separately.",
        request=request)
    job.status = FieldJob.Status.APPROVED
    job.allow_work_before_payment = True
    job.client = c.client
    job.contract_site = site
    job.response_due_at = response_due
    job.site_lat, job.site_lng = site.site_lat, site.site_lng
    job.save(update_fields=["status", "allow_work_before_payment", "client", "contract_site", "response_due_at",
                            "site_lat", "site_lng", "updated_at"])
    return job


def book_visit(site, user=None, request=None):
    """Book the next routine visit for a site."""
    c = site.contract
    if c.status != ServiceContract.Status.ACTIVE:
        raise ValidationError("The contract isn't active.")
    open_visit = site.jobs.filter(source="contract").exclude(status__in=["completed", "confirmed", "rejected", "cancelled"]).first()
    if open_visit:
        raise ValidationError(f"Visit {open_visit.reference} is already booked for {site.name}.")
    day = max(site.next_visit_on or timezone.localdate(), timezone.localdate())
    when = timezone.make_aware(datetime.combine(day, time(9, 0)))
    job = _dispatch(site, user, source="contract", when=when, request=request,
                    description=f"Routine maintenance visit, {c.name} ({c.reference}), site: {site.name}.\nScope:\n- " +
                                "\n- ".join(c.scope_list))
    step = _interval_months(c)
    if step:
        site.next_visit_on = add_months(day, step)
        site.save(update_fields=["next_visit_on"])
    return job


def log_callout(site, problem, user=None, request=None):
    """A fault reported by the client: dispatch now with a response deadline from the contract."""
    c = site.contract
    if c.status != ServiceContract.Status.ACTIVE:
        raise ValidationError("The contract isn't active.")
    if not problem.strip():
        raise ValidationError("Describe the fault.")
    now = timezone.now()
    due = now + timedelta(hours=c.response_hours)
    job = _dispatch(site, user, source="callout", when=now, response_due=due, request=request,
                    description=f"CALL-OUT under contract {c.reference}, site: {site.name}.\nFault reported: {problem.strip()}\n"
                                f"Arrive by {timezone.localtime(due):%a %d %b %H:%M} (contract response time {c.response_hours} h).")
    from apps.network.services import _tell_office
    _tell_office(f"Contract call-out {job.reference}", f"{site} — arrive by {timezone.localtime(due):%H:%M %d %b}", job)
    return job


@transaction.atomic
def bill(contract, user=None, request=None, today=None):
    """Raise the invoice for the next billing period, issue it (email and KRA eTIMS when on) and move the date on."""
    from apps.invoices.models import Invoice, InvoiceItem
    from apps.invoices.services import issue_invoice, recalculate
    contract = ServiceContract.objects.select_for_update().get(pk=contract.pk)
    today = today or timezone.localdate()
    if contract.status != ServiceContract.Status.ACTIVE or not contract.next_bill_on:
        raise ValidationError("The contract isn't active.")
    start = contract.next_bill_on
    if start > contract.end_date:
        raise ValidationError("The contract has ended; nothing more to bill.")
    end = min(add_months(start, contract.months) - timedelta(days=1), contract.end_date)
    amount = contract.amount_per_period
    full_end = add_months(start, contract.months) - timedelta(days=1)
    if end < full_end:  # last, shorter period is pro-rated by days
        amount = (amount * Decimal((end - start).days + 1) / Decimal((full_end - start).days + 1)).quantize(Decimal("0.01"))
    client = contract.client
    sites = contract.sites.filter(is_active=True).count()
    inv = Invoice.objects.create(client=client, country=client.country, currency=client.country.currency,
                                 issue_date=today, due_date=today + timedelta(days=contract.payment_days),
                                 tax_rate=client.country.default_tax_rate, created_by=user,
                                 notes=f"Maintenance contract {contract.reference}: {contract.name}.",
                                 terms_and_conditions=f"Payment due within {contract.payment_days} days. Covers routine visits and call-outs "
                                                      f"as set out in the contract.")
    InvoiceItem.objects.create(invoice=inv, quantity=Decimal("1"), unit="period", unit_price=amount,
                               description=f"Maintenance contract {contract.name}: {start:%d %b %Y} to {end:%d %b %Y}, "
                                           f"{sites} site{'s' if sites != 1 else ''}")
    recalculate(inv)
    ContractInvoice.objects.create(contract=contract, invoice=inv, period_start=start, period_end=end)
    contract.next_bill_on = end + timedelta(days=1)
    if contract.next_bill_on > contract.end_date:
        contract.next_bill_on = None
    contract.save(update_fields=["next_bill_on", "updated_at"])
    issue_invoice(inv, user, request=request, send_email=bool(client.email))
    return inv


def run_daily(today=None):
    """Bill contracts that are due, book routine visits due within a week, end expired contracts."""
    today = today or timezone.localdate()
    billed = booked = ended = 0
    for c in ServiceContract.objects.filter(status=ServiceContract.Status.ACTIVE, next_bill_on__lte=today):
        try:
            bill(c, today=today)
            billed += 1
        except ValidationError:
            pass
    for site in ContractSite.objects.filter(is_active=True, contract__status=ServiceContract.Status.ACTIVE,
                                            next_visit_on__lte=today + timedelta(days=7)).select_related("contract"):
        try:
            book_visit(site)
            booked += 1
        except ValidationError:
            pass
    for c in ServiceContract.objects.filter(status=ServiceContract.Status.ACTIVE, end_date__lt=today):
        c.status = ServiceContract.Status.ENDED
        c.save(update_fields=["status", "updated_at"])
        ended += 1
    return {"billed": billed, "visits": booked, "ended": ended}


def sla_stats(contract):
    from apps.network.models import FieldJob
    calls = FieldJob.objects.filter(contract_site__contract=contract, source="callout")
    done = [j for j in calls if j.sla_met is not None]
    met = sum(1 for j in done if j.sla_met)
    times = [((j.arrived_at or j.started_at) - j.created_at).total_seconds() / 3600 for j in done]
    return {"callouts": calls.count(), "measured": len(done), "met": met,
            "rate": round(met * 100 / len(done)) if done else None,
            "avg_hours": round(sum(times) / len(times), 1) if times else None,
            "open": calls.exclude(status__in=["completed", "confirmed", "rejected", "cancelled"]).count()}
