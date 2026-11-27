"""The 3D home-page hero: wired in, self-hosted, and safe for every visitor."""
import re
from pathlib import Path

from django.conf import settings
from django.test import TestCase
from django.urls import reverse

STATIC = Path(settings.BASE_DIR) / "static"


class Hero3DTests(TestCase):
    def test_home_page_offers_the_3d_hero(self):
        r = self.client.get(reverse("website:home"))
        self.assertContains(r, 'data-hero3d="/static/js/kp-hero3d.js"')
        self.assertContains(r, "js/kp-hero3d-loader.js")
        # the photo stays in the page, so visitors without 3D see the normal hero
        self.assertContains(r, 'class="kp-hero__bg"')

    def test_bundle_is_not_loaded_directly(self):
        """Only the small loader is in the page; it decides whether the 3D bundle is downloaded."""
        html = self.client.get(reverse("website:home")).content.decode()
        self.assertNotRegex(html, r'<script[^>]+src="[^"]*kp-hero3d\.js"')

    def test_other_pages_do_not_load_it(self):
        html = self.client.get(reverse("website:contact")).content.decode()
        self.assertNotIn("kp-hero3d", html)

    def test_built_files_exist_and_are_self_hosted(self):
        bundle = (STATIC / "js" / "kp-hero3d.js").read_text(encoding="utf-8")
        self.assertGreater(len(bundle), 100_000)
        self.assertIn("three.js", bundle[:300])
        self.assertIsNone(re.search(r"https?://(?!www\.w3\.org|github\.com|threejs\.org)[a-z0-9.-]+\.[a-z]{2,}/[^\s\"']*\.(js|glb|gltf|hdr|png|jpg)", bundle))
        self.assertTrue((STATIC / "vendor" / "three" / "LICENSE.txt").exists())

    def test_loader_skips_devices_that_should_not_run_it(self):
        loader = (STATIC / "js" / "kp-hero3d-loader.js").read_text(encoding="utf-8")
        for check in ("prefers-reduced-motion: reduce", "saveData", "innerWidth < 992", "deviceMemory", "hardwareConcurrency",
                      "webgl2", '"kp-3d"', "requestIdleCallback"):
            self.assertIn(check, loader)

    def test_scene_protects_itself(self):
        src = (Path(settings.BASE_DIR) / "frontend" / "hero3d" / "main.js").read_text(encoding="utf-8")
        for guard in ("swiftshader|llvmpipe", "IntersectionObserver", "visibilitychange", "function degrade", "webglcontextlost",
                      "composerWorks"):
            self.assertIn(guard, src)

    def test_reduced_motion_hides_it_in_css_too(self):
        css = (STATIC / "css" / "site.css").read_text(encoding="utf-8")
        self.assertIn("@media (prefers-reduced-motion: reduce) { .kp-hero__3d { display: none; } }", css)
