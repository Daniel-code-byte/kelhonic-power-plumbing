from apps.website.templatetags.site_tags import tr
from django.shortcuts import get_object_or_404, render
from django.urls import reverse

from apps.projects.models import Project

from .models import ServiceCategory


def service_list(request):
    categories = ServiceCategory.objects.active().prefetch_related("services")
    return render(request, "website/services.html", {"categories": categories, "crumbs": [("Services", None)]})


def service_detail(request, slug):
    category = get_object_or_404(ServiceCategory.objects.active(), slug=slug)
    return render(
        request,
        "website/service_detail.html",
        {
            "category": category,
            "crumbs": [("Services", reverse("services:list")), (tr(category, "short_title"), None)],
            "services": category.services.filter(is_active=True),
            "related_projects": Project.objects.public().filter(category=category)[:3],
            "other_categories": ServiceCategory.objects.active().exclude(pk=category.pk),
        },
    )
