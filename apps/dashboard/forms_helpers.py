"""Small helpers shared by dashboard views."""
from django.shortcuts import render


def bind_fieldsets(form, fieldsets):
    """Turn [(legend, [names])] into [(legend, [BoundField])] for the generic form template."""
    out = []
    for legend, names in fieldsets or []:
        out.append((legend, [form[n] for n in names if n in form.fields]))
    return out


def render_form(request, form, *, title, cancel_url, fieldsets=None, intro="", submit_label="Save", crumbs=None,
                template="dashboard/generic/form.html", extra=None):
    ctx = {
        "form": form, "page_title": title, "page_intro": intro, "cancel_url": cancel_url,
        "submit_label": submit_label, "bound_fieldsets": bind_fieldsets(form, fieldsets) if fieldsets else None,
        "crumbs": crumbs or [(title, None)],
    }
    ctx.update(extra or {})
    return render(request, template, ctx)
