from django.contrib.sitemaps import Sitemap
from django.urls import reverse

from apps.careers.models import JobVacancy
from apps.projects.models import Project
from apps.services.models import ServiceCategory


class Bilingual:
    """Each public page is listed in English and Kiswahili, with hreflang alternates."""
    i18n = True
    alternates = True
    x_default = True


class StaticSitemap(Bilingual, Sitemap):
    priority = 0.8
    changefreq = "monthly"

    def items(self):
        return [
            "website:home", "website:about", "website:team", "services:list", "projects:list", "website:industries",
            "careers:list", "blog:list", "enquiries:request", "callcenter:request", "care:plans", "network:areas", "website:contact", "website:faq", "network:find",
            "network:verify", "network:request", "website:privacy", "website:terms", "website:cookies", "website:refund", "privacy:request",
        ]

    def location(self, item):
        return reverse(item)


class ServiceSitemap(Bilingual, Sitemap):
    priority = 0.9

    def items(self):
        return ServiceCategory.objects.active()

    def lastmod(self, obj):
        return obj.updated_at


class ProjectSitemap(Bilingual, Sitemap):
    priority = 0.6

    def items(self):
        return Project.objects.public()

    def lastmod(self, obj):
        return obj.updated_at


class VacancySitemap(Bilingual, Sitemap):
    priority = 0.5

    def items(self):
        return JobVacancy.objects.open()


class TownSitemap(Bilingual, Sitemap):
    """Electricians/Plumbers in <town>, only where verified technicians cover the town."""
    priority = 0.7
    changefreq = "weekly"

    def items(self):
        from apps.network import areas
        return [(k, t.slug) for k in areas.TRADES for t in areas.covered_towns(k)]

    def location(self, item):
        return reverse(f"network:town_{item[0]}", args=[item[1]])


from apps.blog.sitemaps import PostSitemap  # noqa: E402

sitemaps = {
    "tips": PostSitemap,
    "static": StaticSitemap,
    "services": ServiceSitemap,
    "projects": ProjectSitemap,
    "careers": VacancySitemap,
    "towns": TownSitemap,
}
