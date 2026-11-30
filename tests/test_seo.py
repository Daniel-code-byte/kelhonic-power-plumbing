"""SEO: structured data, social tags, canonical/hreflang, noindex on private areas, sitemap, RSS."""
import json
import re
from datetime import timedelta

from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.blog.models import Post
from apps.careers.models import JobVacancy
from apps.core.models import CountryConfiguration
from apps.website.seo import opening_hours


def graph(html):
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', html, re.S)
    return json.loads(m.group(1))["@graph"]


def types(html):
    out = []
    for n in graph(html):
        t = n["@type"]
        out += t if isinstance(t, list) else [t]
    return out


def meta(html, name):
    m = re.search(r'<meta (?:property|name)="%s" content="(.*?)">' % re.escape(name), html)
    return m.group(1) if m else None


@override_settings(GOOGLE_SITE_VERIFICATION="g-code-123", BING_SITE_VERIFICATION="")
class SeoTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        cls.ke = CountryConfiguration.objects.get(code="KE")

    def html(self, path, **kw):
        r = self.client.get(path, **kw)
        self.assertEqual(r.status_code, 200, path)
        return r.content.decode()

    def test_company_offices_and_website_on_every_page(self):
        h = self.html("/")
        t = types(h)
        for needed in ("Organization", "WebSite", "Electrician", "Plumber"):
            self.assertIn(needed, t)
        org = next(n for n in graph(h) if n["@type"] == "Organization")
        self.assertTrue(org["logo"]["url"].endswith(".png"))
        self.assertIn("Kenya", [a["name"] for a in org["areaServed"]])

    def test_social_tags_use_page_title_and_description(self):
        h = self.html("/about/")
        self.assertNotIn("__PAGE_", h)
        title = re.search(r"<title>(.*?)</title>", h).group(1)
        self.assertEqual(meta(h, "og:title"), title)
        self.assertEqual(meta(h, "og:description"), meta(h, "description"))
        self.assertTrue(meta(h, "og:image").endswith("/static/images/og-default.png"))
        self.assertEqual(meta(h, "twitter:card"), "summary_large_image")
        self.assertEqual(meta(h, "og:url"), "http://testserver/about/")
        self.assertEqual(meta(h, "google-site-verification"), "g-code-123")
        self.assertIsNone(meta(h, "msvalidate.01"))

    def test_canonical_and_hreflang(self):
        h = self.html("/tips/?page=2&utm_source=x")
        self.assertIn('<link rel="canonical" href="http://testserver/tips/?page=2">', h)
        h = self.html("/about/")
        self.assertIn('hreflang="x-default" href="http://testserver/about/"', h)
        self.assertIn('hreflang="sw" href="http://testserver/sw/about/"', h)

    def test_breadcrumbs_and_faq(self):
        h = self.html("/faq/")
        t = types(h)
        self.assertIn("BreadcrumbList", t)
        self.assertIn("FAQPage", t)
        faq = next(n for n in graph(h) if n["@type"] == "FAQPage")
        self.assertTrue(faq["mainEntity"][0]["acceptedAnswer"]["text"])

    def test_service_page(self):
        from apps.services.models import ServiceCategory
        cat = ServiceCategory.objects.active().first()
        h = self.html(cat.get_absolute_url())
        svc = next(n for n in graph(h) if n["@type"] == "Service")
        self.assertEqual(svc["provider"]["@id"], "http://testserver/#organization")

    def test_job_posting_only_while_open(self):
        v = JobVacancy.objects.create(title="Electrician", slug="electrician", country=self.ke, work_location="Maralal",
                                      summary="S", description="Do wiring.", requirements="Grade test 1\nTwo years",
                                      is_published=True, deadline=timezone.localdate() + timedelta(days=5))
        h = self.html(v.get_absolute_url())
        job = next(n for n in graph(h) if n["@type"] == "JobPosting")
        self.assertEqual(job["employmentType"], "FULL_TIME")
        self.assertEqual(job["jobLocation"]["address"]["addressCountry"], "KE")
        self.assertIn("Grade test 1", job["description"])
        v.deadline = timezone.localdate() - timedelta(days=1)
        v.save()
        r = self.client.get(v.get_absolute_url())
        if r.status_code == 200:
            self.assertNotIn("JobPosting", types(r.content.decode()))

    def test_article(self):
        p = Post.objects.create(title="Check your earthing", category="safety", excerpt="Why earthing matters.", body="Intro.")
        h = self.html(p.get_absolute_url())
        art = next(n for n in graph(h) if n["@type"] == "BlogPosting")
        self.assertEqual(art["headline"], "Check your earthing")
        self.assertEqual(meta(h, "og:type"), "article")
        self.assertEqual(h.count('property="og:type"'), 1)

    def test_rss_feed(self):
        Post.objects.create(title="Solar care", category="power", excerpt="Keep panels clean.", body="x")
        r = self.client.get("/tips/feed/")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"<rss", r.content)
        self.assertIn(b"Solar care", r.content)
        self.assertIn('type="application/rss+xml"', self.html("/"))

    def test_private_areas_are_noindex(self):
        for path in ("/dashboard/login/", "/portal/login/"):
            r = self.client.get(path)
            self.assertEqual(r.get("X-Robots-Tag"), "noindex, nofollow", path)
        self.assertIsNone(self.client.get("/").get("X-Robots-Tag"))
        self.assertIsNone(self.client.get("/request/").get("X-Robots-Tag"))
        h = self.html("/")
        self.assertIn('content="index, follow', h)
        self.assertEqual(h.count('name="robots"'), 1)

    def test_noindex_pages_have_one_robots_tag(self):
        r = self.client.get("/no-such-page/")
        h = r.content.decode()
        self.assertEqual(h.count('name="robots"'), 1)
        self.assertIn('name="robots" content="noindex"', h)

    def test_sitemap_hreflang_matches_pages(self):
        r = self.client.get("/sitemap.xml")
        body = r.content.decode()
        self.assertNotIn('hreflang="en-gb"', body)
        self.assertIn('hreflang="en"', body)
        self.assertIn('hreflang="x-default"', body)
        self.assertNotIn("/verify/", body)

    def test_opening_hours_parser(self):
        self.assertEqual(opening_hours("Mon–Fri: 8:00–17:00\nSaturday 9am - 1pm\nSunday: closed"),
                         ["Mo-Fr 08:00-17:00", "Sa 09:00-13:00"])
        self.assertEqual(opening_hours("Mon - Sat, 7:30 - 18:00"), ["Mo-Sa 07:30-18:00"])
        self.assertEqual(opening_hours(""), [])
