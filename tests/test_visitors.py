"""Cookie-free visitor analytics."""
from django.urls import reverse

from apps.visitors.models import Conversion, PageView

from .test_network import Base

UA = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 Chrome/126 Mobile Safari/537.36"


class Visitors(Base):
    def get(self, url, **extra):
        return self.client.get(url, HTTP_USER_AGENT=UA, **extra)

    def test_counts_views_without_cookies_or_ip(self):
        r = self.get("/?utm_source=facebook&utm_campaign=december", HTTP_REFERER="https://www.facebook.com/")
        self.assertFalse(any(k for k in r.cookies if k not in ("csrftoken",)), r.cookies)  # no tracking cookie
        self.get(reverse("services:list"), HTTP_REFERER="http://testserver/")
        v1, v2 = PageView.objects.order_by("pk")
        self.assertEqual((v1.source, v1.utm_campaign, v1.device, v1.is_entry), ("campaign", "december", "mobile", True))
        self.assertEqual((v2.source, v2.is_entry), ("internal", False))
        self.assertEqual(v1.visitor, v2.visitor)
        self.assertEqual(len(v1.visitor), 16)
        fields = {f.name for f in PageView._meta.fields}
        self.assertFalse({"ip", "ip_address", "user_agent"} & fields)

    def test_skips_bots_staff_private_pages_and_do_not_track(self):
        self.client.get("/", HTTP_USER_AGENT="Googlebot/2.1")
        self.get("/", HTTP_DNT="1")
        self.get("/", HTTP_SEC_GPC="1")
        self.get(reverse("dashboard:login"))
        self.client.force_login(self.boss)
        self.get("/")
        self.assertEqual(PageView.objects.count(), 0)

    def test_quote_request_counts_as_conversion_linked_to_entry_page(self):
        self.get(reverse("services:list"), HTTP_REFERER="https://www.google.com/")
        url = reverse("enquiries:request")
        # record a conversion as the form submit would, within a request
        from apps.visitors import tracking
        from django.test import RequestFactory
        req = RequestFactory().post(url, HTTP_USER_AGENT=UA, HTTP_REFERER="http://testserver" + url)
        token = tracking.current_request.set(req)
        try:
            tracking.record_conversion("quote")
        finally:
            tracking.current_request.reset(token)
        c = Conversion.objects.get()
        self.assertEqual((c.kind, c.entry_path, c.source, c.path), ("quote", reverse("services:list"), "search", url))

    def test_technician_call_tap_is_a_conversion_and_dashboard_renders(self):
        self.get(reverse("network:find") + "?trade=electrician")
        self.client.post(reverse("network:track", args=[self.pro.slug, "call"]), HTTP_USER_AGENT=UA)
        self.assertTrue(Conversion.objects.filter(kind="call").exists())
        self.client.force_login(self.boss)
        h = self.client.get(reverse("visitors:dashboard")).content.decode()
        self.assertIn("Pages that bring enquiries", h)
        self.assertIn("/find/", h)
        self.client.force_login(self.tech_user)
        self.assertEqual(self.client.get(reverse("visitors:dashboard")).status_code, 403)
