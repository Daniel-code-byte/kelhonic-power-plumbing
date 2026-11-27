"""
Business reports. Each report is a function returning headers, rows and
summary lines computed from live records. Money is grouped per currency
and never converted or summed across currencies.
"""
from dataclasses import dataclass, field
from datetime import date

from django.db.models import Count, F, Q, Sum
from django.utils import timezone

from apps.accounts.permissions import Perm
from apps.clients.models import Client
from apps.core.models import CountryConfiguration, CurrencyConfiguration
from apps.core.money import ZERO
from apps.employees.models import Employee
from apps.enquiries.models import Enquiry
from apps.finance.models import Expense, Payment
from apps.invoices.models import Invoice
from apps.projects.models import Project
from apps.quotations.models import Quotation
from apps.services.models import ServiceCategory


@dataclass
class Params:
    date_from: date | None = None
    date_to: date | None = None
    country: str = ""          # country code
    department: int | None = None


@dataclass
class Result:
    headers: list
    rows: list
    summary: list = field(default_factory=list)


def _dates(qs, fieldname, p):
    if p.date_from:
        qs = qs.filter(**{f"{fieldname}__gte": p.date_from})
    if p.date_to:
        qs = qs.filter(**{f"{fieldname}__lte": p.date_to})
    return qs


def _money_summary(qs, amount_field, label):
    out = []
    for cur in CurrencyConfiguration.objects.filter(is_active=True):
        total = qs.filter(currency=cur).aggregate(s=Sum(amount_field))["s"] or ZERO
        out.append(f"{label} ({cur.code}): {cur.symbol} {total:,.2f}")
    return out


# ------------------------------------------------------------------------------------------
def enquiries_report(p):
    qs = _dates(Enquiry.objects.filter(is_archived=False).select_related("service", "assigned_to"), "created_at__date", p)
    if p.country:
        qs = qs.filter(country=p.country)
    rows = [(e.reference, e.created_at.strftime("%Y-%m-%d"), e.full_name, e.get_country_display(), e.service.short_title,
             e.get_project_type_display(), e.get_status_display(), e.assigned_to.get_full_name() if e.assigned_to else "") for e in qs]
    by_status = qs.values("status").annotate(c=Count("id"))
    won = qs.filter(status="won").count()
    closed = qs.filter(status__in=["won", "lost"]).count()
    summary = [f"Total enquiries: {qs.count()}"] + [f"{Enquiry.Status(r['status']).label}: {r['c']}" for r in by_status]
    if closed:
        summary.append(f"Win rate (won ÷ closed): {won / closed:.0%}")
    return Result(["Reference", "Received", "Name", "Country", "Service", "Type", "Status", "Assigned"], rows, summary)


def clients_report(p):
    qs = _dates(Client.objects.filter(is_archived=False).select_related("country"), "created_at__date", p)
    if p.country:
        qs = qs.filter(country__code=p.country)
    qs = qs.annotate(n_q=Count("quotations", distinct=True), n_p=Count("projects", distinct=True), n_i=Count("invoices", distinct=True))
    rows = [(c.client_number, c.name, c.organisation, c.get_category_display(), c.country.name, c.created_at.date(), c.n_q, c.n_p, c.n_i) for c in qs]
    return Result(["Client ID", "Name", "Organisation", "Category", "Country", "Registered", "Quotations", "Projects", "Invoices"],
                  rows, [f"Clients: {qs.count()}"])


def quotations_report(p):
    qs = _dates(Quotation.objects.filter(is_archived=False).select_related("client", "currency"), "issue_date", p)
    if p.country:
        qs = qs.filter(country__code=p.country)
    rows = [(q.number, q.issue_date, q.client.name, q.project_title, q.get_status_display(), q.currency.code, f"{q.grand_total:,.2f}") for q in qs]
    sent = qs.filter(status__in=["sent", "accepted", "rejected", "expired"]).count()
    acc = qs.filter(status="accepted").count()
    summary = [f"Quotations: {qs.count()}"] + _money_summary(qs, "grand_total", "Total quoted")
    if sent:
        summary.append(f"Acceptance rate (accepted ÷ sent): {acc / sent:.0%}")
    return Result(["Number", "Issued", "Client", "Project", "Status", "Currency", "Total"], rows, summary)


def sales_report(p):
    """Accepted quotations = won sales."""
    qs = _dates(Quotation.objects.filter(is_archived=False, status="accepted").select_related("client", "currency", "service_category"),
                "issue_date", p)
    if p.country:
        qs = qs.filter(country__code=p.country)
    rows = [(q.number, q.responded_at.date() if q.responded_at else q.issue_date, q.client.name, q.service_category.short_title,
             q.currency.code, f"{q.grand_total:,.2f}", q.prepared_by.get_full_name() if q.prepared_by else "") for q in qs]
    return Result(["Quotation", "Won on", "Client", "Service", "Currency", "Value", "Prepared by"], rows,
                  [f"Won quotations: {qs.count()}"] + _money_summary(qs, "grand_total", "Sales value"))


def projects_report(p):
    qs = _dates(Project.objects.filter(is_archived=False, is_sample=False).select_related("client", "category", "country", "currency", "project_manager"),
                "created_at__date", p)
    if p.country:
        qs = qs.filter(country__code=p.country)
    if p.department:
        qs = qs.filter(assignments__employee__department_id=p.department).distinct()
    rows = [(x.reference, x.title, x.client.name if x.client else "", x.category.short_title, x.country.name, x.get_status_display(),
             f"{x.progress}%", x.expected_completion_date or "", "Yes" if x.is_overdue else "",
             f"{x.currency.code} {x.contract_value:,.2f}" if x.contract_value is not None and x.currency else "") for x in qs]
    by = qs.values("status").annotate(c=Count("id"))
    return Result(["Project ID", "Title", "Client", "Service", "Country", "Status", "Progress", "Due", "Overdue", "Contract value"], rows,
                  [f"Projects: {qs.count()}"] + [f"{Project.Status(r['status']).label}: {r['c']}" for r in by]
                  + [f"Overdue: {sum(1 for x in qs if x.is_overdue)}"])


def employees_report(p):
    qs = Employee.objects.filter(is_archived=False).select_related("department", "country").annotate(
        active=Count("assignments", filter=~Q(assignments__project__status__in=["completed", "cancelled"]), distinct=True))
    if p.country:
        qs = qs.filter(country__code=p.country)
    if p.department:
        qs = qs.filter(department_id=p.department)
    rows = [(e.employee_number, e.full_name, e.department.name, e.position, e.country.name, e.get_employment_status_display(),
             e.licence_expiry or "", e.active) for e in qs]
    by = qs.values("department__name").annotate(c=Count("id"))
    return Result(["Employee no.", "Name", "Department", "Position", "Country", "Status", "Licence expiry", "Active projects"], rows,
                  [f"Employees: {qs.count()}"] + [f"{r['department__name']}: {r['c']}" for r in by])


def invoices_report(p):
    qs = _dates(Invoice.objects.countable().select_related("client", "currency"), "issue_date", p)
    if p.country:
        qs = qs.filter(country__code=p.country)
    rows = [(i.number, i.issue_date, i.due_date, i.client.name, i.get_status_display(), i.currency.code, f"{i.total:,.2f}",
             f"{i.amount_paid:,.2f}", f"{i.outstanding:,.2f}") for i in qs]
    return Result(["Invoice", "Issued", "Due", "Client", "Status", "Currency", "Total", "Paid", "Outstanding"], rows,
                  [f"Invoices: {qs.count()}"] + _money_summary(qs, "total", "Invoiced") + _money_summary(qs, "amount_paid", "Paid"))


def payments_report(p):
    qs = _dates(Payment.objects.filter(is_archived=False).select_related("client", "invoice", "currency"), "payment_date", p)
    if p.country:
        qs = qs.filter(invoice__country__code=p.country)
    rows = [(x.reference, x.payment_date, x.client.name, x.invoice.number, x.get_method_display(), x.transaction_reference,
             x.currency.code, f"{x.amount:,.2f}") for x in qs]
    by = qs.values("method").annotate(c=Count("id"))
    return Result(["Receipt", "Date", "Client", "Invoice", "Method", "Txn ref.", "Currency", "Amount"], rows,
                  _money_summary(qs, "amount", "Received") + [f"{dict(Payment._meta.get_field('method').choices)[r['method']]}: {r['c']} payment(s)" for r in by])


def expenses_report(p):
    qs = _dates(Expense.objects.filter(is_archived=False).select_related("project", "currency"), "expense_date", p)
    if p.country:
        qs = qs.filter(country__code=p.country)
    if p.department:
        qs = qs.filter(project__assignments__employee__department_id=p.department).distinct()
    rows = [(e.reference, e.expense_date, e.get_category_display(), e.project.reference if e.project else "", e.description,
             e.supplier, e.get_approval_status_display(), e.currency.code, f"{e.amount:,.2f}") for e in qs]
    approved = qs.filter(approval_status="approved")
    return Result(["Reference", "Date", "Category", "Project", "Description", "Supplier", "Approval", "Currency", "Amount"], rows,
                  _money_summary(approved, "amount", "Approved expenses") + _money_summary(qs.filter(approval_status="pending"), "amount", "Pending approval"))


def outstanding_report(p):
    qs = Invoice.objects.outstanding().select_related("client", "currency").annotate(bal=F("total") - F("amount_paid"))
    qs = _dates(qs, "issue_date", p)
    if p.country:
        qs = qs.filter(country__code=p.country)
    today = date.today()
    rows = []
    for i in qs.order_by("due_date"):
        days = (today - i.due_date).days
        bucket = "Not yet due" if days <= 0 else "1–30 days" if days <= 30 else "31–60 days" if days <= 60 else "61–90 days" if days <= 90 else "Over 90 days"
        rows.append((i.number, i.client.name, i.due_date, bucket, i.currency.code, f"{i.total:,.2f}", f"{i.outstanding:,.2f}"))
    summary = []
    for cur in CurrencyConfiguration.objects.filter(is_active=True):
        s = qs.filter(currency=cur).aggregate(t=Sum("bal"))["t"] or ZERO
        summary.append(f"Outstanding ({cur.code}): {cur.symbol} {s:,.2f}")
    return Result(["Invoice", "Client", "Due", "Overdue by", "Currency", "Total", "Balance"], rows, summary)


def country_report(p):
    rows = []
    for c in CountryConfiguration.objects.active():
        enq = _dates(Enquiry.objects.filter(is_archived=False, country=c.code), "created_at__date", p).count()
        quotes = _dates(Quotation.objects.filter(is_archived=False, country=c), "issue_date", p)
        won = quotes.filter(status="accepted").aggregate(s=Sum("grand_total"))["s"] or ZERO
        prj = _dates(Project.objects.filter(is_archived=False, is_sample=False, country=c), "created_at__date", p).count()
        inv = _dates(Invoice.objects.countable().filter(country=c), "issue_date", p).aggregate(s=Sum("total"))["s"] or ZERO
        paid = _dates(Payment.objects.filter(is_archived=False, invoice__country=c), "payment_date", p).aggregate(s=Sum("amount"))["s"] or ZERO
        sym = c.currency.symbol
        rows.append((c.name, enq, quotes.count(), f"{sym} {won:,.2f}", prj, f"{sym} {inv:,.2f}", f"{sym} {paid:,.2f}"))
    return Result(["Country", "Enquiries", "Quotations", "Won value", "Projects", "Invoiced", "Received"], rows,
                  ["Each country's money is in its own currency; nothing is converted."])


def service_report(p):
    rows = []
    for s in ServiceCategory.objects.order_by("order"):
        enq = _dates(Enquiry.objects.filter(is_archived=False, service=s), "created_at__date", p)
        quotes = _dates(Quotation.objects.filter(is_archived=False, service_category=s), "issue_date", p)
        prj = _dates(Project.objects.filter(is_archived=False, is_sample=False, category=s), "created_at__date", p)
        if p.country:
            enq, quotes, prj = enq.filter(country=p.country), quotes.filter(country__code=p.country), prj.filter(country__code=p.country)
        won = {cur.code: quotes.filter(status="accepted", currency=cur).aggregate(v=Sum("grand_total"))["v"] or ZERO
               for cur in CurrencyConfiguration.objects.filter(is_active=True)}
        rows.append((s.short_title, enq.count(), quotes.count(), quotes.filter(status="accepted").count(), prj.count(),
                     " / ".join(f"{k} {v:,.2f}" for k, v in won.items())))
    return Result(["Service line", "Enquiries", "Quotations", "Accepted", "Projects", "Won value"], rows)


def network_report(p):
    """One row per technician: jobs logged, paid and confirmed, money collected by Kelhonic, payouts, and contact signals."""
    from apps.network.models import ContactEvent, FieldJob, Payout, Professional
    rows, summary = [], []
    jobs_all = _dates(FieldJob.objects.select_related("invoice", "invoice__currency"), "created_at__date", p)
    if p.country:
        jobs_all = jobs_all.filter(town__region__country__code=p.country)
    for pro in Professional.objects.select_related("employee").order_by("display_name"):
        jobs = jobs_all.filter(professional=pro)
        paid = [j for j in jobs if j.invoice and j.invoice.status == "paid"]
        contacts = _dates(ContactEvent.objects.filter(professional=pro, kind__in=["call", "whatsapp"]), "created_at__date", p).count()
        collected = sum((j.invoice.total for j in paid), ZERO)
        cur = paid[0].invoice.currency.code if paid else ""
        payouts = _dates(Payout.objects.filter(professional=pro), "created_at__date", p)
        paid_out = sum((x.amount for x in payouts.filter(status="paid")), ZERO)
        due = sum((x.amount for x in payouts.filter(status="pending")), ZERO)
        rows.append((pro.display_name, pro.get_profession_display(), contacts, jobs.count(), len(paid),
                     jobs.filter(status="confirmed").count(), cur, f"{collected:,.2f}", f"{paid_out:,.2f}", f"{due:,.2f}"))
    summary.append(f"Field jobs logged: {jobs_all.count()}")
    summary.append(f"Paid in full: {sum(1 for j in jobs_all if j.invoice and j.invoice.status == 'paid')}")
    summary.append(f"Waiting for approval: {jobs_all.filter(status='logged').count()}")
    return Result(["Technician", "Trade", "Calls & WhatsApps", "Jobs logged", "Paid jobs", "Confirmed", "Currency",
                   "Collected by Kelhonic", "Paid to technician", "Payout due"], rows, summary)


def callcenter_report(p):
    """One row per call-back request, with how fast the customer was first called and how it ended."""
    from apps.callcenter.models import CallbackRequest
    qs = _dates(CallbackRequest.objects.select_related("assigned_to"), "created_at__date", p)
    if p.country:
        qs = qs.filter(country=p.country)
    rows, waits, on_time, reached = [], [], 0, 0
    for r in qs.order_by("-created_at"):
        wait = ""
        if r.first_contact_at:
            mins = max(0, int((r.first_contact_at - r.created_at).total_seconds() // 60))
            waits.append(mins)
            wait = mins
            reached += 1
            on_time += r.first_contact_at <= r.due_at
        rows.append((r.reference, timezone.localtime(r.created_at).strftime("%Y-%m-%d %H:%M"), r.full_name, r.phone,
                     r.get_country_display(), r.get_topic_display(), r.get_source_display(), r.get_priority_display(),
                     r.get_status_display(), r.get_outcome_display() if r.outcome else "",
                     (r.assigned_to.get_full_name() or r.assigned_to.username) if r.assigned_to else "", r.attempts.count(), wait))
    total = qs.count()
    summary = [f"Call-back requests: {total}",
               f"Completed: {qs.filter(status='completed').count()}",
               f"Unreachable: {qs.filter(status='unreachable').count()}",
               f"Still open: {qs.filter(status__in=CallbackRequest.OPEN).count()}"]
    if waits:
        waits.sort()
        summary.append(f"Median time to first call: {waits[len(waits) // 2]} min")
        summary.append(f"Called on time: {round(100 * on_time / reached)}%")
    return Result(["Reference", "Received", "Customer", "Phone", "Country", "About", "Source", "Priority", "Status",
                   "Outcome", "Handled by", "Calls made", "Minutes to first call"], rows, summary)


def refunds_report(p):
    """Every refund with who asked, who approved and how it was paid back."""
    from apps.finance.models import Refund
    qs = _dates(Refund.objects.select_related("invoice", "invoice__client", "payment", "currency", "requested_by", "approved_by"),
                "created_at__date", p)
    if p.country:
        qs = qs.filter(invoice__country__code=p.country)
    name = lambda u: (u.get_full_name() or u.username) if u else ""  # noqa: E731
    rows = [(r.reference, timezone.localtime(r.created_at).strftime("%Y-%m-%d"), r.invoice.client.display_name, r.invoice.number,
             r.payment.reference, r.currency.code, f"{r.amount:,.2f}", r.get_method_display(), r.get_status_display(),
             name(r.requested_by), name(r.approved_by), r.transaction_reference or r.gateway_id, r.reason[:120])
            for r in qs.order_by("-created_at")]
    summary = _money_summary(qs.filter(status=Refund.Status.COMPLETED), "amount", "Refunded")
    summary.append(f"Waiting for approval: {qs.filter(status=Refund.Status.REQUESTED).count()}")
    return Result(["Refund", "Requested", "Client", "Invoice", "Receipt", "Currency", "Amount", "Method", "Status",
                   "Requested by", "Approved by", "Refund reference", "Reason"], rows, summary)


def performance_report(p):
    """Technician performance: completion, punctuality, ratings, problems and commission."""
    from datetime import datetime, time
    from apps.network import performance
    from apps.network.models import Professional
    pros = list(Professional.objects.filter(is_approved=True).order_by("display_name"))
    since = timezone.make_aware(datetime.combine(p.date_from, time.min)) if p.date_from else None
    stats = performance.stats_for(pros, since)
    pct = lambda v: "" if v is None else f"{v}%"  # noqa: E731
    rows = []
    for pro in pros:
        s = stats[pro.pk]
        if not s["jobs"]:
            continue
        rows.append((pro.display_name, pro.get_profession_display(), s["jobs"], s["done"], s["lost"], pct(s["completion_rate"]),
                     pct(s["on_time_rate"]), s["turnaround_days"] or "", s["rating"] or "", s["reviews"], s["disputes"], s["claims"],
                     s["currency"] or "", f"{s['earned']:,.2f}", f"{s['paid_out']:,.2f}", f"{s['owed']:,.2f}", s["score"] or ""))
    return Result(["Technician", "Trade", "Jobs", "Finished", "Rejected/cancelled", "Completion", "On time", "Days to finish",
                   "Rating", "Reviews", "Disputes", "Warranty claims", "Currency", "Commission earned", "Paid", "Owed", "Score"],
                  rows, [f"Technicians with jobs: {len(rows)}"])


def warranty_report(p):
    """Warranty claims against finished jobs, and how each was settled."""
    from apps.care.models import WarrantyClaim
    qs = _dates(WarrantyClaim.objects.select_related("job", "job__professional", "repair_job", "handled_by"), "created_at__date", p)
    if p.country:
        qs = qs.filter(job__town__region__country__code=p.country)
    rows = [(c.reference, timezone.localtime(c.created_at).strftime("%Y-%m-%d"), c.customer_name, c.job.reference,
             c.job.professional.display_name, "Yes" if c.within_warranty else "No", c.get_status_display(),
             c.repair_job.reference if c.repair_job else "", c.resolution[:120]) for c in qs]
    summary = [f"Claims: {qs.count()}", f"Accepted: {qs.filter(status__in=['approved', 'resolved']).count()}",
               f"Not covered: {qs.filter(status='rejected').count()}", f"Open: {qs.filter(status__in=WarrantyClaim.OPEN).count()}"]
    return Result(["Claim", "Received", "Customer", "Original job", "Technician", "Within warranty", "Status", "Repair visit", "Outcome"],
                  rows, summary)


def plans_report(p):
    """Maintenance plan customers, status, visits and billing."""
    from apps.care.models import PlanSubscription
    qs = _dates(PlanSubscription.objects.select_related("plan", "plan__country", "town", "invoice", "preferred_professional"),
                "created_at__date", p)
    if p.country:
        qs = qs.filter(plan__country__code=p.country)
    rows = [(s.reference, s.customer_name, s.phone, s.plan.name, s.get_status_display(), s.start_date or "", s.next_visit_on or "",
             f"{s.visits_done}/{s.plan.visits_per_year}", s.preferred_professional.display_name if s.preferred_professional else "",
             s.invoice.number if s.invoice else "", s.invoice.get_status_display() if s.invoice else "") for s in qs]
    return Result(["Reference", "Customer", "Phone", "Plan", "Status", "Started", "Next visit", "Visits", "Technician", "Invoice",
                   "Invoice status"], rows,
                  [f"Active plans: {qs.filter(status='active').count()}", f"Waiting to start: {qs.filter(status='requested').count()}"])


def stock_report(p):
    """Stock on hand per store, valued at average cost."""
    from apps.stock.models import StockLevel
    qs = StockLevel.objects.select_related("material", "material__currency", "store").filter(material__is_active=True)
    if p.country:
        qs = qs.filter(store__country__code=p.country)
    rows, totals = [], {}
    for l in qs.order_by("store__name", "material__name"):
        value = l.quantity * l.material.cost_price
        totals[l.material.currency.code] = totals.get(l.material.currency.code, 0) + value
        rows.append((l.store.name, l.material.code, l.material.name, l.material.get_category_display(), f"{l.quantity:g}", l.material.unit,
                     f"{l.material.cost_price:,.2f}", f"{value:,.2f}", l.material.currency.code, "Yes" if l.is_low else ""))
    return Result(["Store", "Code", "Material", "Category", "On hand", "Unit", "Average cost", "Value", "Currency", "Low"], rows,
                  [f"Stock value {k}: {v:,.2f}" for k, v in totals.items()])


def materials_used_report(p):
    """Materials used on jobs, with cost and selling value."""
    from apps.stock.models import JobMaterial
    qs = _dates(JobMaterial.objects.select_related("job", "material", "store", "job__professional"), "issued_at__date", p)
    rows = [(timezone.localtime(u.issued_at).strftime("%Y-%m-%d"), u.job.reference, u.job.professional.display_name, u.material.name,
             u.store.name, f"{u.used:g}", u.material.unit, f"{u.cost:,.2f}", f"{u.used * u.unit_price:,.2f}") for u in qs]
    return Result(["Date", "Job", "Technician", "Material", "Store", "Used", "Unit", "Cost", "Selling value"], rows,
                  [f"Lines: {len(rows)}"])


REPORTS = {
    "enquiries": ("Enquiry report", enquiries_report, Perm.VIEW_ENQUIRIES, False),
    "clients": ("Client report", clients_report, Perm.VIEW_CLIENTS, False),
    "quotations": ("Quotation report", quotations_report, Perm.VIEW_QUOTATIONS, False),
    "sales": ("Sales report", sales_report, Perm.VIEW_REPORTS, False),
    "projects": ("Project report", projects_report, Perm.VIEW_PROJECTS, True),
    "employees": ("Employee report", employees_report, Perm.MANAGE_EMPLOYEES, True),
    "invoices": ("Invoice report", invoices_report, Perm.VIEW_FINANCIALS, False),
    "payments": ("Payment report", payments_report, Perm.VIEW_FINANCIALS, False),
    "expenses": ("Expense report", expenses_report, Perm.VIEW_FINANCIALS, True),
    "outstanding": ("Outstanding balances", outstanding_report, Perm.VIEW_FINANCIALS, False),
    "countries": ("Country performance", country_report, Perm.VIEW_REPORTS, False),
    "services": ("Service line performance", service_report, Perm.VIEW_REPORTS, False),
    "network": ("Technician network", network_report, Perm.VIEW_NETWORK, False),
    "calls": ("Call desk", callcenter_report, Perm.MANAGE_CALL_CENTER, False),
    "refunds": ("Refunds", refunds_report, Perm.MANAGE_REFUNDS, False),
    "performance": ("Technician performance", performance_report, Perm.VIEW_ANALYTICS, False),
    "warranty": ("Warranty claims", warranty_report, Perm.CUSTOMER_CARE, False),
    "plans": ("Maintenance plans", plans_report, Perm.CUSTOMER_CARE, False),
    "stock": ("Stock on hand", stock_report, Perm.VIEW_STOCK, False),
    "materials": ("Materials used on jobs", materials_used_report, Perm.VIEW_STOCK, False),
}
