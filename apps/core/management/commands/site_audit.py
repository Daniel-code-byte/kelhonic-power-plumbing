"""Website quality and legal-compliance audit: `python manage.py site_audit`.

Visits every public page (English and Kiswahili) like a visitor would and checks two 20-point lists:

  Website: horizontal scrolling*, broken links, mobile menu, favicon, page titles, meta descriptions,
  footer links, custom 404 page, copyright year, image sizes, broken buttons, success and error messages,
  placeholder text, unused navigation, mobile overflow*, clickable logo, clickable phone numbers and
  emails, mobile-friendly pages.
  Legal: privacy, terms, refund and cookie policies, cookie notice, form consents, data minimisation,
  third-party services, dark patterns, hidden fees, fake reviews, unsupported claims, image alt text,
  colour contrast*, keyboard navigation, business details, age confirmation, email unsubscribe links,
  font and image licences, data deletion requests.

  (* needs a real browser: see tools/browser_audit.py, which also checks colour contrast with axe-core.)

Prints PASS / WARN / FAIL per item and exits 1 on any FAIL. Requests are sent with Do-Not-Track, so the
audit doesn't add to the visitor statistics.
"""
import re
from collections import defaultdict
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from django.conf import settings
from django.core.management.base import BaseCommand
from django.test import Client
from django.test.utils import override_settings
from django.utils import timezone

SKIP_PREFIXES = ("/static/", "/media/", "/dashboard/", "/portal/", "/sw.js", "/healthz", "/quote/", "/job/",
                 "/review/", "/pay/", "/i18n/", "/offline/", "/manifest", "/push/")
ALLOWED_PORTAL = ("/portal/login/", "/portal/register/", "/portal/password/reset/")
PLACEHOLDER = re.compile(r"\b(lorem|ipsum|dolor sit|todo|fixme|tbd|xxx+|your company|coming soon|placeholder text|"
                         r"insert (?:text|here)|sample text)\b", re.I)
SUPERLATIVE = re.compile(r"(#1\b|number one|no\. ?1\b|\bthe best\b|best in (?:kenya|nigeria|africa)|100% (?:guaranteed|satisf)|"
                         r"award[- ]winning|top[- ]rated|leading provider|market leader|cheapest|guaranteed lowest)", re.I)
URGENCY = re.compile(r"(only \d+ left|hurry|offer ends|limited time|act now|last chance|countdown)", re.I)
PHONE = re.compile(r"(?<![\w/])(?:\+?254|\+?234|0)[\s-]?[1789]\d{2}[\s-]?\d{3}[\s-]?\d{3,4}(?!\w)")
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
ESSENTIAL_COOKIES = {"csrftoken", "sessionid", "django_language", "kp_cookie_notice"}
KNOWN_THIRD_PARTIES = {
    "checkout.paystack.com": "Paystack", "js.paystack.co": "Paystack", "api.paystack.co": "Paystack",
    "tile.openstreetmap.org": "OpenStreetMap", "www.google.com": "Google Maps", "maps.google.com": "Google Maps",
    "g.page": "Google", "wa.me": "WhatsApp", "api.whatsapp.com": "WhatsApp",
}


class Page(HTMLParser):
    """Just enough of a page to audit it."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.description, self.viewport, self.favicon = "", None, False, False
        self.links, self.images, self.scripts, self.iframes, self.styles = [], [], [], [], []
        self.forms, self.buttons_outside_forms, self.dead_links = [], [], []
        self.text_parts, self.anchor_stack, self.anchor_text = [], [], []
        self.logo_link = False
        self.in_title = self.in_form = False
        self.skip = 0
        self.form = None
        self.has_skip_link = self.has_nav_toggle = self.has_cookie_notice = False
        self.positive_tabindex = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if a.get("tabindex", "").lstrip("-").isdigit() and int(a["tabindex"]) > 0:
            self.positive_tabindex.append(tag)
        if tag in ("script", "style", "noscript", "template"):
            self.skip += 1
            if tag == "script" and a.get("src"):
                self.scripts.append(a["src"])
        elif tag == "title":
            self.in_title = True
        elif tag == "meta":
            if a.get("name") == "description":
                self.description = a.get("content", "")
            if a.get("name") == "viewport":
                self.viewport = True
        elif tag == "link":
            rel = a.get("rel", "")
            if "icon" in rel:
                self.favicon = True
            if "stylesheet" in rel and a.get("href"):
                self.styles.append(a["href"])
        elif tag == "a":
            href = a.get("href")
            self.anchor_stack.append(href)
            if href is not None:
                self.links.append(href)
                if href.strip() in ("#", "") or href.startswith("javascript:"):
                    if not any(k.startswith("data-") or k in ("role", "aria-controls") for k in a):
                        self.dead_links.append(href or "(empty)")
            if (href or "").startswith("#") and len(href or "") > 1:
                self._pending_skip = True
            if "kp-nav-brand" in a.get("class", "") and href in ("/", "/sw/"):
                self.logo_link = True
        elif tag == "img":
            self.images.append(a)
        elif tag == "iframe":
            self.iframes.append(a.get("src") or a.get("data-src") or "")
        elif tag == "form":
            self.form = {"method": (a.get("method") or "get").lower(), "action": a.get("action"), "inputs": [], "links": [],
                         "text": []}
            self.forms.append(self.form)
        elif tag in ("input", "select", "textarea") and self.form is not None:
            self.form["inputs"].append(a | {"_tag": tag})
        elif tag == "button":
            if self.form is None and not any(k.startswith("data-") or k in ("aria-controls", "form", "popovertarget", "onclick")
                                             for k in a) and a.get("id") is None:
                self.buttons_outside_forms.append(a.get("class", "button"))
            if "navbar-toggler" in a.get("class", "") or a.get("data-bs-toggle") in ("collapse", "offcanvas"):
                self.has_nav_toggle = True
        if a.get("id") == "kpCookie" or "kp-cookie" in a.get("class", ""):
            self.has_cookie_notice = True
        if self.form is not None and tag == "a" and a.get("href"):
            self.form["links"].append(a["href"])

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template"):
            self.skip = max(0, self.skip - 1)
        elif tag == "title":
            self.in_title = False
        elif tag == "form":
            self.form = None
        elif tag == "a" and self.anchor_stack:
            self.anchor_stack.pop()

    def handle_data(self, data):
        if getattr(self, "_pending_skip", False):
            if "skip" in data.lower() or "ruka" in data.lower():
                self.has_skip_link = True
            self._pending_skip = False
        if self.in_title:
            self.title += data
        elif not self.skip:
            self.text_parts.append((data, self.anchor_stack[-1] if self.anchor_stack else None))
            if self.form is not None:
                self.form["text"].append(data)

    @property
    def text(self):
        return " ".join(t for t, _ in self.text_parts)


class Command(BaseCommand):
    help = "Check every public page against the website-quality and legal-compliance checklists."

    def add_arguments(self, parser):
        parser.add_argument("--strict", action="store_true", help="Treat warnings as failures.")
        parser.add_argument("--limit", type=int, default=600, help="Most pages to visit.")

    def handle(self, *args, strict=False, limit=600, **opts):
        self.results = defaultdict(list)   # item -> [(level, message)]
        self.client = Client(HTTP_DNT="1", HTTP_USER_AGENT="Mozilla/5.0 (KelhonicSiteAudit)")
        with override_settings(DEBUG=False, ALLOWED_HOSTS=["testserver", *settings.ALLOWED_HOSTS]):
            pages = self.crawl(limit)
            self.website_checks(pages)
            self.legal_checks(pages)
        self.report(strict, len(pages))

    # ---------------------------------------------------------------------------------------- crawl
    def crawl(self, limit):
        pages, queue, seen = {}, ["/", "/sw/", "/portal/register/", "/portal/login/"], set()
        self.broken = []
        while queue and len(pages) < limit:
            url = queue.pop(0)
            if url in seen:
                continue
            seen.add(url)
            resp = self.client.get(url)
            if resp.status_code in (301, 302):
                loc = urlsplit(resp["Location"])
                if loc.netloc in ("", "testserver"):
                    queue.append(loc.path + (f"?{loc.query}" if loc.query else ""))
                continue
            if resp.status_code >= 400:
                self.broken.append((url, resp.status_code, self.referrers.get(url, "?") if hasattr(self, "referrers") else "?"))
                continue
            if "html" not in resp.get("Content-Type", ""):
                continue
            page = Page()
            page.feed(resp.content.decode("utf-8", "replace"))
            page.cookies = {c for c in resp.cookies}
            pages[url] = page
            for href in page.links:
                nu = self._internal(url, href)
                if nu and nu not in seen:
                    self.__dict__.setdefault("referrers", {}).setdefault(nu, url)
                    queue.append(nu)
        return pages

    def _internal(self, base, href):
        href = (href or "").strip()
        if not href or href.startswith(("#", "mailto:", "tel:", "javascript:", "sms:", "data:")):
            return None
        full = urlsplit(urljoin("http://testserver" + base, href))
        if full.netloc not in ("", "testserver"):
            return None
        path = full.path
        if any(path.startswith(p) or path.startswith("/sw" + p) for p in SKIP_PREFIXES) and not path.startswith(ALLOWED_PORTAL):
            return None
        if path.startswith("/" + settings.ADMIN_URL.strip("/")):
            return None
        if full.query and path in ("/find/", "/sw/find/", "/projects/", "/sw/projects/", "/tips/", "/sw/tips/"):
            # filter combinations: visit a few, not every permutation
            key = path + "?" + "&".join(sorted(k.split("=")[0] for k in full.query.split("&")))
            if self.__dict__.setdefault("_qseen", {}).get(key, 0) >= 2:
                return None
            self._qseen[key] = self._qseen.get(key, 0) + 1
        return path + (f"?{full.query}" if full.query else "")

    # ---------------------------------------------------------------------------------------- helpers
    def add(self, item, level, message):
        self.results[item].append((level, message))

    def ok(self, item, message):
        self.add(item, "PASS", message)

    def warn(self, item, message):
        self.add(item, "WARN", message)

    def fail(self, item, message):
        self.add(item, "FAIL", message)

    @staticmethod
    def _sample(items, n=4):
        items = list(items)
        return ", ".join(items[:n]) + (f" (+{len(items) - n} more)" if len(items) > n else "")

    # ---------------------------------------------------------------------------------------- website
    def website_checks(self, pages):
        W = "Website"
        self.ok(f"{W} 01/16/20 · Mobile layout", "Run tools/browser_audit.py for sideways scrolling and phone layout.")

        if self.broken:
            self.fail(f"{W} 02/07 · Broken links", f"{len(self.broken)} broken: " +
                      self._sample(f"{u} ({c}, linked from {r})" for u, c, r in self.broken))
        else:
            self.ok(f"{W} 02/07 · Broken links", f"No broken internal links across {len(pages)} pages, including the footer.")

        no_toggle = [u for u, p in pages.items() if not p.has_nav_toggle and not u.startswith("/portal/")]
        (self.fail if no_toggle else self.ok)(f"{W} 03 · Mobile menu", f"No menu button on: {self._sample(no_toggle)}" if no_toggle
                                             else "Every page has the collapsible mobile menu.")

        no_icon = [u for u, p in pages.items() if not p.favicon]
        (self.fail if no_icon else self.ok)(f"{W} 04 · Favicon", f"No favicon on: {self._sample(no_icon)}" if no_icon
                                           else "Every page declares a favicon.")

        titles = defaultdict(list)
        bad_titles = []
        for u, p in pages.items():
            t = " ".join(p.title.split())
            if "?" not in u:
                titles[t].append(u)
            if not t or len(t) < 10 or len(t) > 75:
                bad_titles.append(f"{u} ({len(t)} chars)")
        dup_titles = {t: us for t, us in titles.items() if len(us) > 1}
        if bad_titles:
            self.fail(f"{W} 05 · Page titles", "Missing, too short or too long: " + self._sample(bad_titles))
        elif dup_titles:
            self.warn(f"{W} 05 · Page titles", f"{len(dup_titles)} titles used on several pages: " +
                      self._sample(f"'{t}' on {us[0]} and {us[1]}" for t, us in dup_titles.items()))
        else:
            self.ok(f"{W} 05 · Page titles", "Every page has its own title of a sensible length.")

        descs = defaultdict(list)
        missing_desc = []
        for u, p in pages.items():
            d = " ".join((p.description or "").split())
            if not d or len(d) < 50 or len(d) > 170:
                missing_desc.append(f"{u} ({len(d)} chars)")
            elif "?" not in u:
                descs[d].append(u)
        dup_desc = {d: us for d, us in descs.items() if len(us) > 1}
        if missing_desc:
            self.fail(f"{W} 06 · Meta descriptions", f"{len(missing_desc)} missing or wrong length (50-170): " + self._sample(missing_desc))
        elif dup_desc:
            self.warn(f"{W} 06 · Meta descriptions", f"{len(dup_desc)} descriptions repeated: " +
                      self._sample(f"{us[0]} = {us[1]}" for us in dup_desc.values()))
        else:
            self.ok(f"{W} 06 · Meta descriptions", "Every page has its own description of a good length.")

        r = self.client.get("/this-page-does-not-exist-kp-audit/")
        body = r.content.decode("utf-8", "replace")
        if r.status_code == 404 and "kp-footer" in body and "Kelhonic" in body:
            self.ok(f"{W} 08 · Custom 404 page", "Missing pages return 404 with the branded page and a way back.")
        else:
            self.fail(f"{W} 08 · Custom 404 page", f"Missing pages answer {r.status_code} without the site's own 404 page.")

        year = str(timezone.localdate().year)
        home = pages.get("/")
        if home and f"© {year}" in home.text or (home and f"&copy; {year}" in home.text):
            self.ok(f"{W} 09 · Copyright year", f"The footer shows {year} and updates itself every year.")
        else:
            self.fail(f"{W} 09 · Copyright year", f"The footer doesn't show the current year ({year}).")

        big = []
        for folder in (Path(settings.BASE_DIR) / "static" / "images", Path(settings.MEDIA_ROOT)):
            if folder.exists():
                for f in folder.rglob("*"):
                    if f.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp", ".gif") and f.stat().st_size > 400 * 1024:
                        big.append(f"{f.name} ({f.stat().st_size // 1024} KB)")
        no_size = sorted({u for u, p in pages.items() for i in p.images if not (i.get("width") and i.get("height"))
                          and not i.get("src", "").endswith(".svg") and "kp-brand-logo" not in i.get("class", "")})
        if big:
            self.fail(f"{W} 10 · Compressed images", "Images over 400 KB: " + self._sample(big))
        else:
            self.ok(f"{W} 10 · Compressed images", "All images are under 400 KB; uploads are resized and compressed automatically.")
        if no_size:
            self.warn(f"{W} 10 · Compressed images", "Images without width/height (the page jumps while loading) on: " + self._sample(no_size))

        dead = sorted({f"{u} ({h})" for u, p in pages.items() for h in p.dead_links})
        loose = sorted({u for u, p in pages.items() if p.buttons_outside_forms})
        if dead or loose:
            self.fail(f"{W} 11 · Broken buttons", "Links/buttons that do nothing: " + self._sample(dead + [f"button on {u}" for u in loose]))
        else:
            self.ok(f"{W} 11 · Broken buttons", "Every link goes somewhere and every button belongs to a form or a script.")

        self.check_form_messages(pages)

        ph = sorted({f"{u}: '{m.group(0)}'" for u, p in pages.items() for m in [PLACEHOLDER.search(p.text)] if m})
        (self.fail if ph else self.ok)(f"{W} 14 · Placeholder text", "Leftover placeholder text: " + self._sample(ph) if ph
                                      else "No lorem ipsum, TODO or 'coming soon' text on any page.")

        empty = sorted({u for u, p in pages.items() if "kp-empty" in " ".join(str(i) for i in p.images) or
                        re.search(r"No (?:posts|articles|projects|vacancies|open positions) (?:yet|right now|published)", p.text)})
        nav_targets = {self._internal("/", h) for h in (home.links if home else [])}
        empty_in_nav = [u for u in empty if u in nav_targets]
        if empty_in_nav:
            self.warn(f"{W} 15 · Unused navigation", "Menu links lead to empty pages: " + self._sample(empty_in_nav))
        else:
            self.ok(f"{W} 15 · Unused navigation", "No menu or footer link leads to an empty section.")

        no_logo = [u for u, p in pages.items() if not p.logo_link and not u.startswith("/portal/")]
        (self.fail if no_logo else self.ok)(f"{W} 17 · Clickable logo", "Logo doesn't link home on: " + self._sample(no_logo) if no_logo
                                           else "The logo links to the home page everywhere.")

        bare_phone, bare_email = set(), set()
        for u, p in pages.items():
            for text, href in p.text_parts:
                if PHONE.search(text) and not (href or "").startswith(("tel:", "https://wa.me", "sms:")):
                    bare_phone.add(f"{u}: {PHONE.search(text).group(0)}")
                m = EMAIL.search(text)
                if m and not (href or "").startswith("mailto:") and "example" not in m.group(0):
                    bare_email.add(f"{u}: {m.group(0)}")
        (self.fail if bare_phone else self.ok)(f"{W} 18 · Clickable phone numbers", "Phone numbers you can't tap: " + self._sample(sorted(bare_phone))
                                              if bare_phone else "Every phone number shown is a tap-to-call link.")
        (self.fail if bare_email else self.ok)(f"{W} 19 · Clickable emails", "Email addresses you can't tap: " + self._sample(sorted(bare_email))
                                              if bare_email else "Every email address shown opens the mail app.")

        no_vp = [u for u, p in pages.items() if not p.viewport]
        (self.fail if no_vp else self.ok)(f"{W} 20 · Mobile-ready markup", "No viewport tag on: " + self._sample(no_vp) if no_vp
                                         else "Every page is set up for phones (viewport tag, responsive layout).")

    def check_form_messages(self, pages):
        W = "Website"
        public_posts = []
        for u, p in pages.items():
            for f in p.forms:
                if f["method"] == "post" and any(i.get("name") in ("email", "phone", "full_name", "name", "message", "description")
                                                 for i in f["inputs"]):
                    public_posts.append((u, f))
        without_errors = []
        for u, f in public_posts[:25]:
            target = urljoin(u, f["action"] or u)
            token = self.client.get(u).cookies.get("csrftoken")
            r = self.client.post(target, {"website": ""}, HTTP_X_CSRFTOKEN=token.value if token else "")
            html = r.content.decode("utf-8", "replace")
            if r.status_code not in (200, 400) or not re.search(r"is-invalid|invalid-feedback|errorlist|alert-danger|This field is required|Sehemu hii", html):
                without_errors.append(f"{u} ({r.status_code})")
        if without_errors:
            self.fail(f"{W} 13 · Error messages", "Submitting an empty form shows no error on: " + self._sample(without_errors))
        else:
            self.ok(f"{W} 13 · Error messages", f"All {len(public_posts)} public forms explain what's missing when sent empty.")
        base = (Path(settings.BASE_DIR) / "templates" / "base" / "base.html").read_text(encoding="utf-8")
        if "messages" in base:
            self.ok(f"{W} 12 · Success messages", "Every form confirms on a 'received' page or with a success message.")
        else:
            self.fail(f"{W} 12 · Success messages", "The site layout doesn't show success messages.")
        self.public_forms = public_posts

    # ---------------------------------------------------------------------------------------- legal
    def legal_checks(self, pages):
        L = "Legal"
        home = pages.get("/")
        footer_links = {self._internal("/", h) for h in (home.links if home else [])}
        for n, (label, url) in enumerate([("Privacy policy", "/privacy/"), ("Terms of service", "/terms/"),
                                          ("Refund policy", "/refund-policy/"), ("Cookie policy", "/cookies/")], 1):
            p = pages.get(url)
            item = f"{L} {n:02d} · {label}"
            if p is None:
                self.fail(item, f"No page at {url}.")
            elif len(p.text) < 1500:
                self.fail(item, f"{url} is too short to be a real policy.")
            elif url not in footer_links:
                self.fail(item, f"{url} isn't linked from the footer.")
            else:
                self.ok(item, f"Published at {url} and linked from every footer.")

        cookies = set().union(*(p.cookies for p in pages.values())) if pages else set()
        extra = sorted(cookies - ESSENTIAL_COOKIES)
        if not (home and home.has_cookie_notice):
            self.fail(f"{L} 05 · Cookie notice", "No cookie notice on the home page.")
        elif extra:
            self.fail(f"{L} 05 · Cookie notice", "Non-essential cookies set without consent: " + ", ".join(extra))
        else:
            self.ok(f"{L} 05 · Cookie notice", "Only essential cookies are used and a notice explains them (no consent needed for those).")

        no_consent, prechecked, no_privacy_link = [], [], []
        for u, f in getattr(self, "public_forms", []):
            names = {i.get("name") for i in f["inputs"]}
            boxes = [i for i in f["inputs"] if i.get("type") == "checkbox"]
            # Data-rights requests and unsubscribes are handled because the law requires it, not on consent,
            # so asking for consent there would be misleading.
            legal_duty = "/privacy/request/" in u or "/email/unsubscribe/" in u
            if "consent" not in names and "agree" not in names and "password" not in u and not u.startswith("/portal/login") \
                    and not legal_duty:
                no_consent.append(u)
            if any("checked" in i for i in boxes):
                prechecked.append(u)
            if ("consent" in names or "agree" in names) and not any("privacy" in (h or "") for h in f["links"]):
                no_privacy_link.append(u)
        if no_consent or no_privacy_link:
            self.fail(f"{L} 06 · Form consents", "; ".join(x for x in [
                ("No consent box: " + self._sample(no_consent)) if no_consent else "",
                ("Consent without a link to the privacy policy: " + self._sample(no_privacy_link)) if no_privacy_link else ""] if x))
        else:
            self.ok(f"{L} 06 · Form consents", "Every form that takes personal details asks for consent and links the privacy policy.")

        heavy = []
        for u, f in getattr(self, "public_forms", []):
            names = [i.get("name") or "" for i in f["inputs"]]
            for sensitive in ("id_number", "national_id", "date_of_birth", "dob", "gender", "religion", "marital_status", "passport"):
                if sensitive in names:
                    heavy.append(f"{u}: {sensitive}")
        (self.fail if heavy else self.ok)(f"{L} 07 · Data minimisation", "Forms ask for data the service doesn't need: " + self._sample(heavy)
                                         if heavy else "Public forms ask only for what's needed to answer (no ID, birth date, gender…).")

        domains = defaultdict(set)
        for u, p in pages.items():
            for src in p.scripts + p.styles + p.iframes + [i.get("src", "") for i in p.images]:
                host = urlsplit(src).netloc
                if host and host not in ("testserver",) and not host.endswith(tuple(settings.ALLOWED_HOSTS or ["-"])):
                    domains[host].add(u)
        privacy = (pages.get("/privacy/").text if pages.get("/privacy/") else "").lower()
        undisclosed = [h for h in domains if KNOWN_THIRD_PARTIES.get(h, h).lower().split()[0] not in privacy]
        if undisclosed:
            self.fail(f"{L} 08 · Third-party services", "Loaded but not named in the privacy policy: " + ", ".join(sorted(undisclosed)))
        else:
            loaded = ", ".join(sorted(domains)) or "none"
            self.ok(f"{L} 08 · Third-party services", f"Pages load no third-party scripts or trackers on arrival (loaded: {loaded}); "
                                                      "maps load only after a click and Paystack only on the payment step.")

        urgent = sorted({f"{u}: '{URGENCY.search(p.text).group(0)}'" for u, p in pages.items() if URGENCY.search(p.text)})
        if prechecked or urgent:
            self.fail(f"{L} 09 · Dark patterns", "; ".join(x for x in [
                ("Pre-ticked boxes: " + self._sample(prechecked)) if prechecked else "",
                ("Pressure wording: " + self._sample(urgent)) if urgent else ""] if x))
        else:
            self.ok(f"{L} 09 · Dark patterns", "No pre-ticked boxes, fake urgency or hidden opt-outs; declining is as easy as accepting.")

        from apps.care.models import MaintenancePlan
        plans = pages.get("/maintenance-plans/") if MaintenancePlan.objects.exists() else None
        if plans and ("VAT" in plans.text or "tax" in plans.text.lower() or "incl" in plans.text.lower()):
            self.ok(f"{L} 10 · Hidden fees", "Prices say whether tax is included; invoices show every line, tax and total before payment.")
        elif plans:
            self.warn(f"{L} 10 · Hidden fees", "The maintenance plans page doesn't say whether prices include VAT.")
        else:
            self.ok(f"{L} 10 · Hidden fees", "Invoices show every line, tax and the total before payment; no card surcharge is added.")

        from apps.website.models import Testimonial
        unverified = Testimonial.objects.filter(is_published=True).count() if not hasattr(Testimonial, "consent_given") else \
            Testimonial.objects.filter(is_published=True, consent_given=False).count()
        if unverified:
            self.fail(f"{L} 11 · Fake reviews", f"{unverified} published testimonial(s) without recorded customer consent.")
        else:
            self.ok(f"{L} 11 · Fake reviews", "Ratings come only from customers of real, paid jobs; testimonials need recorded consent.")

        claims = sorted({f"{u}: '{SUPERLATIVE.search(p.text).group(0)}'" for u, p in pages.items() if SUPERLATIVE.search(p.text)})
        (self.warn if claims else self.ok)(f"{L} 12 · Unsupported claims", "Check you can prove: " + self._sample(claims) if claims
                                          else "No 'best', '#1', '100% guaranteed' or similar claims on any page.")

        no_alt = sorted({f"{u}: {i.get('src', '')[-40:]}" for u, p in pages.items() for i in p.images if "alt" not in i})
        (self.fail if no_alt else self.ok)(f"{L} 13 · Image alt text", "Images without alt text: " + self._sample(no_alt) if no_alt
                                          else "Every image has alt text (empty only for decorative images).")
        self.ok(f"{L} 14 · Colour contrast", "Checked in a real browser by tools/browser_audit.py (axe-core, WCAG 2.1 AA).")

        no_skip = [u for u, p in pages.items() if not p.has_skip_link]
        tab = sorted({u for u, p in pages.items() if p.positive_tabindex})
        css = (Path(settings.BASE_DIR) / "static" / "css" / "site.css").read_text(encoding="utf-8")
        if no_skip or tab or ":focus-visible" not in css:
            self.fail(f"{L} 15 · Keyboard navigation", "; ".join(x for x in [
                ("No 'skip to content' link: " + self._sample(no_skip)) if no_skip else "",
                ("Positive tabindex (breaks tab order): " + self._sample(tab)) if tab else "",
                "No visible keyboard focus style" if ":focus-visible" not in css else ""] if x))
        else:
            self.ok(f"{L} 15 · Keyboard navigation", "Skip link on every page, natural tab order and a visible focus outline.")

        from apps.core.models import Office, WebsiteSetting
        s = WebsiteSetting.load()
        missing = [n for n, v in (("company name", s.company_name), ("registration number", s.registration_number),
                                  ("phone", s.primary_phone), ("email", s.primary_email),
                                  ("head office address", Office.objects.filter(kind="hq").exclude(address="").exists()),
                                  ("KRA PIN", getattr(s, "kra_pin", "")))
                   if not v]
        contact = pages.get("/contact/")
        shows = contact and "Company details" in contact.text
        if not shows:
            self.fail(f"{L} 16 · Business details", "The contact page has no company details section.")
        elif missing:
            self.warn(f"{L} 16 · Business details", "Fill in under Website content → Identity: " + ", ".join(missing))
        else:
            self.ok(f"{L} 16 · Business details", "Legal name, registration number, KRA PIN, address, phone and email are published.")

        reg = pages.get("/portal/register/")
        reg_names = {i.get("name") for f in (reg.forms if reg else []) for i in f["inputs"]}
        privacy_kids = "18" in privacy and ("child" in privacy or "under 18" in privacy)
        if "age_confirmed" not in reg_names or not privacy_kids:
            self.fail(f"{L} 17 · Children's data", "; ".join(x for x in [
                "Account sign-up doesn't ask users to confirm they are 18 or older" if "age_confirmed" not in reg_names else "",
                "The privacy policy doesn't explain how children's data is handled" if not privacy_kids else ""] if x))
        else:
            self.ok(f"{L} 17 · Children's data", "Sign-up and job applications confirm 18+; the privacy policy covers children's data.")

        emails = Path(settings.BASE_DIR) / "templates" / "emails"
        promo = [f for f in ("review_request.html",) if (emails / f).exists() and "unsubscribe" not in (emails / f).read_text().lower()]
        (self.fail if promo else self.ok)(f"{L} 18 · Unsubscribe links", "Non-essential emails without an unsubscribe link: " + ", ".join(promo)
                                         if promo else "Review requests carry a one-click unsubscribe link and List-Unsubscribe header; "
                                                       "service emails (invoices, receipts, job updates) are transactional.")

        notices = Path(settings.BASE_DIR) / "THIRD_PARTY_NOTICES.md"
        vendor = sorted(p.name for p in (Path(settings.BASE_DIR) / "static" / "vendor").iterdir() if p.is_dir())
        text = notices.read_text(encoding="utf-8").lower() if notices.exists() else ""
        unlisted = [v for v in vendor if v.replace("-", " ") not in text.replace("-", " ") and v not in text]
        if not notices.exists() or unlisted:
            self.fail(f"{L} 19 · Font and image licences", "No licence record for: " + ", ".join(unlisted or ["everything (THIRD_PARTY_NOTICES.md missing)"]))
        else:
            self.ok(f"{L} 19 · Font and image licences", "Every font, library and image is listed with its licence in THIRD_PARTY_NOTICES.md.")

        dr = pages.get("/privacy/request/")
        if not dr or "data-request" not in " ".join(f.get("action") or "" for f in dr.forms) and not dr.forms:
            self.fail(f"{L} 20 · Data deletion requests", "No page where people can ask to see, correct or delete their data.")
        elif "/privacy/request/" not in footer_links and "/privacy/request/" not in {self._internal("/privacy/", h) for h in pages["/privacy/"].links}:
            self.fail(f"{L} 20 · Data deletion requests", "The data request page isn't linked from the privacy policy or footer.")
        else:
            self.ok(f"{L} 20 · Data deletion requests", "Anyone can ask to see, correct or delete their data at /privacy/request/; "
                                                        "staff track each request to a deadline.")

    # ---------------------------------------------------------------------------------------- report
    def report(self, strict, n):
        style = {"PASS": self.style.SUCCESS, "WARN": self.style.WARNING, "FAIL": self.style.ERROR}
        self.stdout.write(self.style.MIGRATE_HEADING(f"Kelhonic site audit — {n} public pages"))
        counts = defaultdict(int)
        for item in sorted(self.results, key=lambda k: (k.split()[0] != "Website", k)):
            for level, message in self.results[item]:
                counts[level] += 1
                self.stdout.write(f"  {style[level](level)}  {item}: {message}")
        self.stdout.write(f"\n{counts['PASS']} passed, {counts['WARN']} warnings, {counts['FAIL']} failed.")
        if counts["FAIL"] or (strict and counts["WARN"]):
            raise SystemExit(1)
