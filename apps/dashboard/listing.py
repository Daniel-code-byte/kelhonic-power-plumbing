"""
Reusable list-page plumbing: search, select filters, date range,
pagination and CSV export — so each module view stays a few lines.
"""
import csv

from django.core.paginator import Paginator
from django.db.models import Q
from django.http import HttpResponse
from django.utils import timezone
from django.utils.dateparse import parse_date


class Filter:
    def __init__(self, param, label, field, choices, all_label=None):
        self.param, self.label, self.field, self.choices = param, label, field, choices
        self.all_label = all_label or f"All {label.lower()}"


def build_list(request, qs, *, search_fields=(), filters=(), date_field=None, per_page=25, order=None):
    """Apply GET filters and return (page_obj, ctx) for the generic list template."""
    q = request.GET.get("q", "").strip()
    if q and search_fields:
        cond = Q()
        for f in search_fields:
            cond |= Q(**{f"{f}__icontains": q})
        qs = qs.filter(cond)
    active = {}
    filter_ui = []
    for f in filters:
        val = request.GET.get(f.param, "")
        choices = list(f.choices() if callable(f.choices) else f.choices)
        if val and val in {str(c[0]) for c in choices}:
            qs = qs.filter(**{f.field: val})
            active[f.param] = val
        filter_ui.append({"param": f.param, "label": f.label, "all_label": f.all_label,
                          "choices": [(str(v), l) for v, l in choices], "value": val})
    date_from = parse_date(request.GET.get("from", "") or "")
    date_to = parse_date(request.GET.get("to", "") or "")
    if date_field:
        lookup = f"{date_field}__date" if _is_datetime(qs, date_field) else date_field
        if date_from:
            qs = qs.filter(**{f"{lookup}__gte": date_from})
        if date_to:
            qs = qs.filter(**{f"{lookup}__lte": date_to})
    if order:
        qs = qs.order_by(*order)
    page = Paginator(qs, per_page).get_page(request.GET.get("page"))
    ctx = {
        "page_obj": page, "q": q, "filter_ui": filter_ui, "has_search": bool(search_fields),
        "has_dates": bool(date_field), "f_from": request.GET.get("from", ""), "f_to": request.GET.get("to", ""),
        "is_filtered": bool(q or active or date_from or date_to), "querystring": request.GET.urlencode(),
    }
    return qs, page, ctx


def _is_datetime(qs, field):
    try:
        return qs.model._meta.get_field(field.split("__")[0]).get_internal_type() == "DateTimeField"
    except Exception:  # noqa: BLE001
        return False


def csv_response(filename, headers, rows):
    stamp = timezone.localdate().isoformat()
    resp = HttpResponse(content_type="text/csv; charset=utf-8")
    resp["Content-Disposition"] = f'attachment; filename="{filename}-{stamp}.csv"'
    resp.write("﻿")  # Excel-friendly UTF-8 BOM
    w = csv.writer(resp)
    w.writerow(headers)
    for r in rows:
        w.writerow([_safe_cell(c) for c in r])
    return resp


def _safe_cell(value):
    """Neutralise spreadsheet formula injection (=, +, -, @ at the start of a cell)."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s
