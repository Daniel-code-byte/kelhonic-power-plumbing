from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from apps.core.models import CountryConfiguration
from apps.services.models import ServiceCategory

from .models import Project


def map_points(projects=None):
    """Markers for the public map: offices plus public projects that have a position."""
    from apps.core.models import Office
    from apps.website.templatetags.site_tags import tr
    pts = [{"type": "office", "title": o.name, "subtitle": o.address.replace("\n", ", ") or o.town,
            "lat": float(o.latitude), "lng": float(o.longitude), "url": o.directions_url}
           for o in Office.objects.filter(is_published=True, latitude__isnull=False, longitude__isnull=False)]
    qs = projects if projects is not None else Project.objects.public()
    pts += [{"type": "project", "title": p.title, "subtitle": f"{tr(p.category, 'name')} · {p.location}",
             "lat": float(p.latitude), "lng": float(p.longitude), "url": p.get_absolute_url()}
            for p in qs.filter(latitude__isnull=False, longitude__isnull=False).select_related("category")]
    return pts


def project_list(request):
    qs = Project.objects.public()
    categories = ServiceCategory.objects.active()
    countries = CountryConfiguration.objects.active()

    category_slug = request.GET.get("category", "")
    country_code = request.GET.get("country", "").upper()
    if category_slug:
        qs = qs.filter(category__slug=category_slug)
    if country_code:
        qs = qs.filter(country__code=country_code)

    page = Paginator(qs, 9).get_page(request.GET.get("page"))
    return render(
        request,
        "website/projects.html",
        {
            "page_obj": page,
            "filter_categories": categories,
            "filter_countries": countries,
            "active_category": category_slug,
            "active_country": country_code,
            "is_filtered": bool(category_slug or country_code),
            "map_points": map_points(),
            "crumbs": [("Projects", None)],
        },
    )


def project_detail(request, slug):
    project = get_object_or_404(Project.objects.public(), slug=slug)
    return render(
        request,
        "website/project_detail.html",
        {
            "project": project,
            "crumbs": [("Projects", reverse("projects:list")), (project.reference, None)],
            "gallery": project.images.filter(is_public=True).exclude(kind__in=["before", "after"]),
            "before": project.images.filter(is_public=True, kind="before").first(),
            "after": project.images.filter(is_public=True, kind="after").first(),
            "related": Project.objects.public().filter(category=project.category).exclude(pk=project.pk)[:3],
        },
    )
