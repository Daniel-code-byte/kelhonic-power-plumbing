from django.test import TestCase
from django.urls import reverse


class CookieNoticeTests(TestCase):
    def test_notice_rendered_for_first_visit(self):
        r = self.client.get(reverse("website:home"))
        self.assertContains(r, 'id="kpCookie"')

    def test_notice_not_rendered_once_seen(self):
        self.client.cookies["kp_cookie_notice"] = "1"
        for name in ("website:home", "website:about", "website:contact"):
            r = self.client.get(reverse(name))
            self.assertNotContains(r, 'id="kpCookie"')

    def test_notice_marks_itself_seen_when_shown(self):
        r = self.client.get(reverse("website:home"))
        self.assertContains(r, "markSeen();")


class TemplateCommentTests(TestCase):
    def test_no_multiline_hash_comments(self):
        """Django {# #} comments must be on one line, or they print on the page."""
        import pathlib, re
        bad = []
        for p in pathlib.Path("templates").rglob("*"):
            if p.suffix in (".html", ".txt", ".xml"):
                if re.search(r"\{#(?:(?!#\}).)*?\n", p.read_text(), re.S):
                    bad.append(str(p))
        self.assertEqual(bad, [])

    def test_comment_not_rendered(self):
        r = self.client.get(reverse("website:home"))
        self.assertNotContains(r, "Essential-cookies notice")
        self.assertNotContains(r, "{#")
