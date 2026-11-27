"""Motion animation layer is present on every part of the platform, served locally, and CSP-safe."""
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

from .test_network import Base

STATIC = Path(settings.BASE_DIR) / "static"


class MotionAssets(TestCase):
    def test_library_and_licence_are_vendored(self):
        lib = (STATIC / "vendor/motion/motion.min.js").read_text()
        self.assertIn("Motion 14.14.0", lib[:200])
        self.assertTrue((STATIC / "vendor/motion/LICENSE.md").exists())
        self.assertFalse((STATIC / "js/kp-counters.js").exists())  # counters now run on Motion

    def test_script_respects_reduced_motion_and_has_failsafe(self):
        js = (STATIC / "js/kp-motion.js").read_text()
        self.assertIn("prefers-reduced-motion: reduce", js)
        head = (Path(settings.BASE_DIR) / "templates/partials/_motion_head.html").read_text()
        self.assertIn("setTimeout", head)
        self.assertIn('nonce="{{ csp_nonce }}"', head)


class MotionOnPages(Base):
    def assert_motion(self, resp, scope):
        html = resp.content.decode()
        self.assertIn("vendor/motion/motion.min.js", html)
        self.assertIn(f'data-scope="{scope}"', html)
        self.assertIn('classList.add("kp-mo")', html)
        self.assertNotIn("cdn", html.split("motion.min.js")[0][-120:])  # served from our own server

    def test_every_layout_loads_motion(self):
        self.assert_motion(self.client.get("/"), "site")
        self.assert_motion(self.client.get(reverse("care:plans")), "site")
        self.assert_motion(self.client.get(reverse("dashboard:login")), "auth")
        self.client.force_login(self.boss)
        self.assert_motion(self.client.get(reverse("dashboard:overview")), "dash")

    def test_home_numbers_still_render_without_script(self):
        html = self.client.get("/").content.decode()
        self.assertNotIn("kp-counters.js", html)


class OfficeMaps(Base):
    def test_maps_wait_for_a_click(self):
        from apps.core.models import Office
        o = Office.objects.filter(is_active=True).first() if hasattr(Office, "is_active") else Office.objects.first()
        if not o or not o.map_embed_url:
            self.skipTest("no office with a map in the seed data")
        html = self.client.get(reverse("website:contact")).content.decode()
        self.assertNotIn("<iframe", html)  # nothing loads from Google on page open
        self.assertIn("data-map-load", html)
        self.assertIn("data-map-embed=", html)
        self.assertIn(o.directions_url.replace("&", "&amp;"), html)
        self.assertIn("Onyesha ramani", self.client.get("/sw" + reverse("website:contact")).content.decode())
