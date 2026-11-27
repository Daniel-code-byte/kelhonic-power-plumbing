from django.core.cache import cache

from .models import CountryConfiguration, Office, WebsiteSetting


def site_context(request):
    """Globals available to every template: settings, countries, nav services."""
    from apps.services.models import ServiceCategory

    nav = cache.get("core.nav_services")
    if nav is None:
        nav = list(ServiceCategory.objects.active().only("name", "slug", "icon", "short_title"))
        cache.set("core.nav_services", nav, 300)

    has_vacancies = cache.get("core.has_vacancies")
    if has_vacancies is None:
        from apps.careers.models import JobVacancy
        has_vacancies = JobVacancy.objects.open().exists()
        cache.set("core.has_vacancies", has_vacancies, 300)

    return {
        "has_vacancies": has_vacancies,   # hide the Careers link while nothing is open
        "site": WebsiteSetting.load(),
        "countries": CountryConfiguration.objects.active().select_related("currency"),
        "offices": Office.objects.filter(is_published=True).select_related("country"),
        "nav_services": nav,
    }
