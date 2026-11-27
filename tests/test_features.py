"""The 14 website features: every section stays hidden until real content exists,
and each one works once the owner adds it."""
import io
import shutil
import tempfile
from datetime import date, timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone
from PIL import Image

from apps.blog.models import Post
from apps.core.models import CountryConfiguration, Office, WebsiteSetting
from apps.projects.models import Project, ProjectImage
from apps.services.models import ServiceCategory
from apps.website.models import Accreditation, ClientLogo, CompanyStat, Testimonial

TMP = tempfile.mkdtemp()


def img(name="p.jpg", size=(400, 300), colour=(16, 43, 80)):
    buf = io.BytesIO()
    Image.new("RGB", size, colour).save(buf, "JPEG")
    return SimpleUploadedFile(name, buf.getvalue(), content_type="image/jpeg")


@override_settings(MEDIA_ROOT=TMP, PRIVATE_MEDIA_ROOT=TMP)
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        cls.ke = CountryConfiguration.objects.get(code="KE")
        cls.cat = ServiceCategory.objects.get(line="electrical")

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def html(self, url):
        r = self.client.get(url)
        self.assertEqual(r.status_code, 200, url)
        return r.content.decode()


class EmptySectionsHidden(Base):
    """Nothing invented: with no real content, the trust sections don't render at all."""

    def test_home_has_no_empty_trust_sections(self):
        h = self.html("/")
        for marker in ['class="kp-stats"', 'class="kp-logos"', 'id="acc-title"', 'id="t-title"']:
            self.assertNotIn(marker, h)

    def test_projects_page_hides_map_without_positions(self):
        Office.objects.update(latitude=None, longitude=None)
        self.assertNotIn('id="kp-map"', self.html("/projects/"))

    def test_tips_empty_state(self):
        self.assertIn("Articles are on their way", self.html("/tips/"))


class TrustSections(Base):
    def test_stats_counters(self):
        CompanyStat.objects.create(value=120, suffix="+", label="Projects completed", label_sw="Miradi iliyokamilika",
                                   icon="check2-circle", is_published=True)
        h = self.html("/")
        self.assertIn('data-count-to="120"', h)
        self.assertIn("vendor/motion/motion.min.js", h)  # counters run on Motion
        self.assertIn("Miradi iliyokamilika", self.html("/sw/"))

    def test_client_logo_needs_permission(self):
        logo = ClientLogo.objects.create(name="Acme Ltd", logo=img("acme.jpg"), is_published=True, permission_given=False)
        self.assertNotIn("Acme Ltd", self.html("/"))
        logo.permission_given = True
        logo.save()
        self.assertIn('alt="Acme Ltd"', self.html("/"))

    def test_expired_accreditation_is_hidden(self):
        Accreditation.objects.create(name="EPRA Class A", issuer="EPRA", valid_until=date.today() - timedelta(days=1), is_published=True)
        self.assertNotIn("EPRA Class A", self.html("/"))
        Accreditation.objects.create(name="NCA Registration", issuer="NCA", valid_until=date.today() + timedelta(days=300), is_published=True)
        h = self.html("/")
        self.assertIn("NCA Registration", h)
        self.assertIn("NCA Registration", self.html("/about/"))

    def test_testimonial_with_photo(self):
        Testimonial.objects.create(client_name="Jane W.", quote="Neat, safe work.", photo=img("jane.jpg"),
                                   client_approved=True, is_published=True)
        h = self.html("/")
        self.assertIn("Neat, safe work.", h)
        self.assertIn("kp-quote__photo", h)


class ProjectPhotos(Base):
    def setUp(self):
        self.project = Project.objects.create(title="Clinic rewiring", category=self.cat, country=self.ke, location="Maralal",
                                              description="Full rewiring.", is_public=True, latitude=1.0967, longitude=36.6983)

    def test_before_after_slider_and_lightbox(self):
        ProjectImage.objects.create(project=self.project, image=img("b.jpg"), kind=ProjectImage.Kind.BEFORE, is_public=True)
        ProjectImage.objects.create(project=self.project, image=img("a.jpg"), kind=ProjectImage.Kind.AFTER, is_public=True)
        ProjectImage.objects.create(project=self.project, image=img("g.jpg"), caption="Board", is_public=True)
        h = self.html(self.project.get_absolute_url())
        self.assertIn('class="kp-ba"', h)
        self.assertIn('type="range"', h)
        self.assertIn("data-lightbox", h)
        self.assertEqual(h.count("data-lightbox"), 1)  # before/after photos aren't repeated in the gallery
        self.assertIn("kp-gallery.js", h)

    def test_no_slider_without_both_photos(self):
        ProjectImage.objects.create(project=self.project, image=img("b.jpg"), kind=ProjectImage.Kind.BEFORE, is_public=True)
        self.assertNotIn('class="kp-ba"', self.html(self.project.get_absolute_url()))

    def test_uploads_are_stored_as_webp(self):
        pi = ProjectImage.objects.create(project=self.project, image=img("big.jpg", (3200, 2400)), is_public=True)
        self.assertTrue(pi.image.name.endswith(".webp"))
        with Image.open(pi.image.path) as im:
            self.assertLessEqual(max(im.size), 2000)

    def test_map_shows_offices_and_project(self):
        h = self.html("/projects/")
        self.assertIn('id="kp-map"', h)
        self.assertIn("Clinic rewiring", h[h.index('id="kp-map-data"'):])
        self.assertIn("Maralal branch", h[h.index('id="kp-map-data"'):])
        self.assertIn("leaflet.js", h)


class Blog(Base):
    def test_published_and_scheduled_posts(self):
        live = Post.objects.create(title="Check your earthing", category="safety", excerpt="Why earthing matters.",
                                   body="Intro paragraph.\n\n## Signs\n\n- Tingling taps\n- Flickering lights")
        Post.objects.create(title="Future post", category="power", excerpt="Soon.", body="x",
                            published_at=timezone.now() + timedelta(days=3))
        h = self.html("/tips/")
        self.assertIn("Check your earthing", h)
        self.assertNotIn("Future post", h)
        d = self.html(live.get_absolute_url())
        self.assertIn("<h2>Signs</h2>", d)
        self.assertIn("<li>Tingling taps</li>", d)
        self.assertIn("wa.me/?text=", d)
        self.assertIn(live.get_absolute_url(), self.client.get("/sitemap.xml").content.decode())


class WhatsAppQuickReplies(Base):
    def test_panel_with_prefilled_messages(self):
        h = self.html("/")
        self.assertIn('id="kp-wa-panel"', h)
        self.assertEqual(h.count('class="kp-wa__opt"'), 5)
        self.assertIn("https://wa.me/254768294036?text=Hello%20Kelhonic", h)
        self.assertIn("kp-wa.js", h)

    def test_swahili_messages(self):
        self.assertIn("text=Habari%20Kelhonic", self.html("/sw/"))


class DarkMode(Base):
    def test_toggle_and_early_theme_script(self):
        h = self.html("/")
        self.assertIn("data-theme-toggle", h)
        self.assertIn("kp-theme.js", h)
        head = h[:h.index("</head>")]
        self.assertIn('localStorage.getItem("kp-theme")', head)
        self.assertRegex(head, r'<script nonce="[^"]+">\(function\(\)\{var t=null')

    def test_css_has_dark_theme(self):
        from django.contrib.staticfiles import finders
        css = open(finders.find("css/site.css"), encoding="utf-8").read()
        self.assertIn('html[data-theme="dark"]', css)


class Swahili(Base):
    def test_every_public_page_has_a_swahili_version(self):
        for url in ["/", "/about/", "/about/team/", "/services/", "/projects/", "/industries/", "/faq/",
                    "/contact/", "/request-quote/", "/careers/", "/tips/"]:
            h = self.html("/sw" + url)
            self.assertIn('<html lang="sw"', h, url)
        self.assertIn("Omba Nukuu ya Bei", self.html("/sw/"))
        self.assertIn("Kuhusu Kelhonic", self.html("/sw/about/"))

    def test_english_is_default_and_unchanged(self):
        h = self.html("/")
        self.assertIn('<html lang="en"', h)
        self.assertIn("Request a Quote", h)
        self.assertNotIn("Omba Nukuu", h)

    def test_language_switcher_links_to_same_page(self):
        h = self.html("/services/")
        self.assertIn('href="/sw/services/"', h)
        self.assertIn('hreflang="sw" href="http://testserver/sw/services/"', h)
        self.assertIn('href="/services/"', self.html("/sw/services/"))

    def test_company_content_in_swahili_with_english_fallback(self):
        h = self.html("/sw/")
        self.assertIn("Umeme wa Uhakika. Mabomba ya Kutegemewa.", h)
        self.assertIn("Ufungaji na Matengenezo ya Umeme", h)
        site = WebsiteSetting.load()
        site.hero_heading_sw = ""
        site.save()
        self.assertIn(site.hero_heading, self.html("/sw/"))

    def test_owner_edits_are_not_overwritten_by_swahili_defaults(self):
        site = WebsiteSetting.load()
        site.mission, site.mission_sw = "Our own new mission.", ""
        site.save()
        call_command("load_initial_content", verbosity=0)
        site.refresh_from_db()
        self.assertEqual(site.mission_sw, "")

    def test_quote_form_in_swahili_and_submits(self):
        h = self.html("/sw/request-quote/")
        for text in ["Jina kamili", "Chagua nchi", "Simu ya sauti", "Tuma ombi la nukuu"]:
            self.assertIn(text, h)
        r = self.client.post("/sw/request-quote/", {"full_name": "A"}, follow=True)
        self.assertContains(r, "Tafadhali sahihisha")

    def test_dashboard_portal_admin_stay_english(self):
        r = self.client.get("/dashboard/login/", HTTP_ACCEPT_LANGUAGE="sw")
        self.assertEqual(r.headers["Content-Language"], "en-gb")
        self.assertEqual(self.client.get("/sw/dashboard/login/").status_code, 404)

    def test_all_website_text_is_translated(self):
        call_command("compile_swahili", check=True, verbosity=0)
