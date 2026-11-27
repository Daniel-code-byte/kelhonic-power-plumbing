"""Reports hub with CSV, Excel and PDF export, plus the financial summary PDF."""
from io import BytesIO

from django.core.exceptions import PermissionDenied
from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.core.models import CountryConfiguration
from apps.employees.models import Department
from apps.reports.definitions import REPORTS, Params
from apps.reports.pdf import table_pdf

from .listing import _safe_cell, csv_response
from .views_money import pdf_response


def _params(request):
    dep = request.GET.get("department", "")
    return Params(
        date_from=parse_date(request.GET.get("from", "") or ""), date_to=parse_date(request.GET.get("to", "") or ""),
        country=request.GET.get("country", "").upper()[:2], department=int(dep) if dep.isdigit() else None,
    )


def _describe(p):
    bits = []
    if p.date_from or p.date_to:
        bits.append(f"Period: {p.date_from or 'start'} to {p.date_to or 'today'}")
    if p.country:
        bits.append(f"Country: {p.country}")
    if p.department:
        d = Department.objects.filter(pk=p.department).first()
        bits.append(f"Department: {d.name if d else p.department}")
    return " · ".join(bits) or "All records"


@dashboard_required(Perm.VIEW_REPORTS, Perm.VIEW_ENQUIRIES, Perm.VIEW_CLIENTS, Perm.VIEW_PROJECTS, Perm.MANAGE_EMPLOYEES,
                    Perm.VIEW_ANALYTICS, Perm.CUSTOMER_CARE, Perm.MANAGE_REFUNDS, Perm.VIEW_STOCK)
def report_hub(request):
    available = [(k, v[0]) for k, v in REPORTS.items() if has_perm(request.user, v[2])]
    return render(request, "dashboard/reports/hub.html", {
        "available": available, "can_finance": has_perm(request.user, Perm.VIEW_FINANCIALS),
        "crumbs": [("Reports", None)],
    })


@dashboard_required()
def report_view(request, key):
    if key not in REPORTS:
        raise Http404
    title, fn, perm, uses_department = REPORTS[key]
    if not has_perm(request.user, perm):
        raise PermissionDenied
    p = _params(request)
    result = fn(p)
    fmt = request.GET.get("format")
    stamp = timezone.localdate().isoformat()
    if fmt == "csv":
        return csv_response(key, result.headers, result.rows)
    if fmt == "xlsx":
        return _xlsx(title, result, f"{key}-{stamp}.xlsx", _describe(p))
    if fmt == "pdf":
        return pdf_response(table_pdf(title.upper(), _describe(p), result.headers, result.rows, "\n".join(result.summary)),
                            f"{key}-{stamp}.pdf")
    return render(request, "dashboard/reports/view.html", {
        "key": key, "title": title, "result": result, "params": p, "uses_department": uses_department,
        "countries": CountryConfiguration.objects.active(), "departments": Department.objects.all(),
        "f_from": request.GET.get("from", ""), "f_to": request.GET.get("to", ""), "f_country": p.country,
        "f_department": str(p.department or ""), "querystring": request.GET.urlencode(),
        "crumbs": [("Reports", reverse("dashboard:reports")), (title, None)],
    })


def _xlsx(title, result, name, subtitle):
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill

    wb = Workbook()
    ws = wb.active
    ws.title = title[:31]
    ws.append([title])
    ws["A1"].font = Font(bold=True, size=14, color="102B50")
    ws.append([subtitle])
    ws.append([])
    ws.append(result.headers)
    for cell in ws[4]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="102B50")
    for row in result.rows:
        ws.append([_safe_cell(c) if isinstance(c, str) else c for c in row])
    if result.summary:
        ws.append([])
        for line in result.summary:
            ws.append([line])
    for col in ws.columns:
        width = max(len(str(c.value or "")) for c in col[3:] or col)
        ws.column_dimensions[col[0].column_letter].width = min(max(width + 2, 10), 48)
    buf = BytesIO()
    wb.save(buf)
    resp = HttpResponse(buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    resp["Content-Disposition"] = f'attachment; filename="{name}"'
    return resp


@dashboard_required(Perm.VIEW_FINANCIALS)
def financial_summary(request):
    """One-page financial summary PDF across invoices, payments, expenses and balances."""
    from apps.reports.definitions import expenses_report, invoices_report, outstanding_report, payments_report

    p = _params(request)
    rows = []
    for label, fn in [("Invoices", invoices_report), ("Payments", payments_report), ("Expenses", expenses_report),
                      ("Outstanding", outstanding_report)]:
        for line in fn(p).summary:
            rows.append((label, line))
    return pdf_response(table_pdf("FINANCIAL SUMMARY", _describe(p), ["Area", "Figure"], rows,
                                  "Amounts are shown per currency and are never converted."),
                        f"financial-summary-{timezone.localdate().isoformat()}.pdf")
