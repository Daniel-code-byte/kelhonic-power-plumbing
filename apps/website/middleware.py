"""
SEO response tidy-up.

1. Social tags: base.html writes __PAGE_TITLE__ / __PAGE_DESCRIPTION__ in og:title and
   og:description. Here they are replaced with the page's own <title> and meta description,
   so every page shares with its real title on WhatsApp, Facebook, LinkedIn and X without
   each template repeating itself.
2. Private areas (staff dashboard, client portal, admin, payment, job cards, tracking pages)
   get an `X-Robots-Tag: noindex, nofollow` header, so search engines never list them even if
   someone links to them. robots.txt alone only stops crawling, not listing.
"""
import re

from django.conf import settings

_TITLE_RE = re.compile(rb"<title>(.*?)</title>", re.S)
_DESC_RE = re.compile(rb'<meta name="description" content="(.*?)">', re.S)

PRIVATE_PREFIXES = (
    "/dashboard/", "/portal/", "/pay/", "/assistant/", "/job/", "/sw/job/", "/track-request/",
    "/sw/track-request/", "/review/", "/sw/review/", "/report-payment/", "/sw/report-payment/",
    "/request/", "/sw/request/",   # Request-now status pages carry a private token
    "/accounts/", "/sw/accounts/",
)
PUBLIC_EXCEPTIONS = ("/request/", "/sw/request/")   # the request form itself may be listed


class SeoMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.admin_prefix = "/" + settings.ADMIN_URL.lstrip("/")

    def is_private(self, path):
        if path in PUBLIC_EXCEPTIONS:
            return False
        if path.startswith(self.admin_prefix):
            return True
        if any(path.startswith(p) for p in PRIVATE_PREFIXES):
            return True
        return "/track/" in path or "/whatsapp/" in path or path.endswith("/received/")

    def __call__(self, request):
        response = self.get_response(request)
        if self.is_private(request.path):
            response.setdefault("X-Robots-Tag", "noindex, nofollow")
        if (
            not getattr(response, "streaming", False)
            and response.get("Content-Type", "").startswith("text/html")
            and b"__PAGE_" in response.content
        ):
            body = response.content
            head = body[: body.find(b"</head>") + 1 or len(body)]
            t = _TITLE_RE.search(head)
            d = _DESC_RE.search(head)
            title = t.group(1).strip() if t else b""
            desc = d.group(1).strip() if d else b""
            body = body.replace(b"__PAGE_TITLE__", title, 1).replace(b"__PAGE_DESCRIPTION__", desc, 1)
            response.content = body
            if response.has_header("Content-Length"):
                response["Content-Length"] = str(len(body))
        return response
