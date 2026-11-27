"""Town pages for local search: only real coverage, structured data, sitemap, bilingual."""
from django.urls import reverse

from apps.network import areas
from apps.network.models import ServiceArea, Town

from .test_network import Base


class Towns(Base):
    def setUp(self):
        super().setUp()
        areas.clear()

    def test_page_exists_only_where_covered(self):
        url = reverse("network:town_electricians", args=[self.maralal.slug])
        r = self.client.get(url)
        self.assertContains(r, "Electricians in Maralal")
        self.assertContains(r, "Amos Lekuton")
        self.assertContains(r, '"@type": "FAQPage"')
        self.assertContains(r, '"@type": "BreadcrumbList"')
        # no plumbers there, and a town far from any service area has no page
        self.assertEqual(self.client.get(reverse("network:town_plumbers", args=[self.maralal.slug])).status_code, 404)
        far = Town.objects.exclude(region=self.maralal.region).filter(region__country=self.ng).first()
        self.assertEqual(self.client.get(reverse("network:town_electricians", args=[far.slug])).status_code, 404)

    def test_index_sitemap_and_swahili(self):
        self.assertContains(self.client.get(reverse("network:areas")), reverse("network:town_electricians", args=[self.maralal.slug]))
        sm = self.client.get("/sitemap.xml").content.decode()
        self.assertIn(f"/electricians/{self.maralal.slug}/", sm)
        self.assertNotIn(f"/plumbers/{self.maralal.slug}/", sm)
        self.assertEqual(self.client.get("/sw" + reverse("network:town_electricians", args=[self.maralal.slug])).status_code, 200)

    def test_coverage_updates_when_areas_change(self):
        url = reverse("network:town_electricians", args=[self.kitengela.slug])
        self.assertEqual(self.client.get(url).status_code, 404)
        ServiceArea.objects.create(professional=self.pro, town=self.kitengela, radius_km=10)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_other_routes_not_shadowed(self):
        self.assertEqual(self.client.get(reverse("services:list")).status_code, 200)
        self.assertEqual(self.client.get("/find/?trade=electrician&town=%d" % self.maralal.pk).status_code, 200)
