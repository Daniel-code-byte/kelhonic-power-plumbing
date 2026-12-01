"""
Search-engine data for public pages.

Every public page gets, inside <head>:
  * one JSON-LD @graph: the company (Organization), each published office as a local
    Electrician + Plumber business (address, map point, phone, opening hours), the WebSite,
    a BreadcrumbList built from the page's `crumbs`, and a page-specific item:
      - service page  -> Service with its list of services
      - FAQ page      -> FAQPage
      - vacancy page  -> JobPosting (Google for Jobs), only while the vacancy is open
      - tips article  -> BlogPosting
      - project page  -> CreativeWork (completed project, location)
Town pages build their own Service/FAQ/Breadcrumb schema, so the automatic breadcrumb is
skipped there.
"""
import re

from django.conf import settings
from django.templatetags.static import static
from django.urls import reverse
from django.utils.translation import get_language, gettext

from apps.core.utils import json_for_script

DAYS = {"mon": "Mo", "tue": "Tu", "wed": "We", "thu": "Th", "fri": "Fr", "sat": "Sa", "sun": "Su"}
ORDER = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]
_HOURS_RE = re.compile(
    r"^\s*(?P<d1>[a-z]{3})[a-z]*\.?\s*(?:[-–—to]+\s*(?P<d2>[a-z]{3})[a-z]*\.?)?\s*[:,]?\s*"
    r"(?P<h1>\d{1,2})(?:[:.](?P<m1>\d{2}))?\s*(?P<p1>am|pm)?\s*[-–—to]+\s*"
    r"(?P<h2>\d{1,2})(?:[:.](?P<m2>\d{2}))?\s*(?P<p2>am|pm)?\s*$",
    re.I,
)


def _clock(h, m, ampm):
    h, m = int(h), int(m or 0)
    if ampm:
        ampm = ampm.lower()
        if ampm == "pm" and h < 12:
            h += 12
        if ampm == "am" and h == 12:
            h = 0
    if not (0 <= h <= 24 and 0 <= m < 60):
        return None
    return f"{h:02d}:{m:02d}"


def opening_hours(text):
    """'Mon–Fri: 8:00–17:00' / 'Saturday 9am - 1pm' -> ['Mo-Fr 08:00-17:00', 'Sa 09:00-13:00'].
    Lines that cannot be read (e.g. 'Sunday: closed') are skipped."""
    out = []
    for line in (text or "").splitlines():
        m = _HOURS_RE.match(line.strip())
        if not m:
            continue
        d1 = DAYS.get(m["d1"].lower())
        d2 = DAYS.get((m["d2"] or "").lower()) if m["d2"] else None
        start, end = _clock(m["h1"], m["m1"], m["p1"]), _clock(m["h2"], m["m2"], m["p2"])
        if not d1 or not start or not end or (m["d2"] and not d2):
            continue
        days = f"{d1}-{d2}" if d2 and d2 != d1 else d1
        out.append(f"{days} {start}-{end}")
    return out


def _base(request):
    return f"{request.scheme}://{request.get_host()}"


def _abs(request, url):
    if not url:
        return ""
    return url if url.startswith("http") else _base(request) + url


def _clean(d):
    """Drop empty values so the output has no blank fields (Google flags those)."""
    if isinstance(d, dict):
        return {k: _clean(v) for k, v in d.items() if v not in (None, "", [], {})}
    if isinstance(d, list):
        return [_clean(v) for v in d if v not in (None, "", [], {})]
    return d


def social_links(site):
    return [u for u in (site.facebook_url, site.linkedin_url, site.x_url, site.instagram_url,
                        site.youtube_url, site.tiktok_url) if u]


def organization_nodes(request, site, offices, countries):
    base = _base(request)
    org_id = base + "/#organization"
    countries = [c for c in countries if hasattr(c, "code")]   # a page may use "countries" for something else
    country_codes = [c.code for c in countries] or ["KE", "NG"]
    country_names = [c.name for c in countries] or ["Kenya", "Nigeria"]
    langs = ["en", "sw"]
    logo = _abs(request, site.logo.url if site.logo else static("images/logo.png"))
    phone = site.primary_phone
    org = {
        "@type": "Organization",
        "@id": org_id,
        "name": site.company_name,
        "legalName": site.company_name,
        "alternateName": site.short_name,
        "url": base + "/",
        "logo": {"@type": "ImageObject", "url": logo},
        "image": _abs(request, static("images/og-default.png")),
        "slogan": site.slogan,
        "description": gettext("Electrical installation, power and energy solutions, plumbing and drainage services across Kenya and Nigeria."),
        "email": site.primary_email,
        "telephone": phone,
        "sameAs": social_links(site),
        "areaServed": [{"@type": "Country", "name": c} for c in country_names],
        "knowsAbout": ["Electrical installation", "Solar power", "Backup power", "Plumbing", "Drainage", "Water systems"],
        "parentOrganization": _clean({"@type": "Organization", "name": site.parent_company, "url": site.parent_company_url}),
        "taxID": site.kra_pin,
        "identifier": site.registration_number,
        "contactPoint": [_clean({
            "@type": "ContactPoint", "contactType": "customer service", "telephone": phone,
            "email": site.primary_email, "areaServed": country_codes, "availableLanguage": ["English", "Swahili"],
        })] if (phone or site.primary_email) else [],
        "department": [],
    }
    nodes = [org]
    for office in offices:
        oid = f"{base}/#office-{office.pk}"
        org["department"].append({"@id": oid})
        lines = [ln.strip() for ln in (office.address or "").splitlines() if ln.strip()]
        node = {
            "@type": ["Electrician", "Plumber"],
            "@id": oid,
            "name": f"{site.short_name} – {office.town}",
            "parentOrganization": {"@id": org_id},
            "url": base + reverse("website:contact"),
            "image": _abs(request, office.photo.url) if office.photo else _abs(request, static("images/og-default.png")),
            "logo": logo,
            "telephone": office.phone or phone,
            "email": office.email or site.primary_email,
            "address": {
                "@type": "PostalAddress",
                "streetAddress": ", ".join(lines),
                "addressLocality": office.town,
                "addressCountry": office.country.code,
            },
            "openingHours": opening_hours(office.operating_hours),
            "priceRange": "$$",
            "sameAs": social_links(site),
            "knowsLanguage": langs,
        }
        if office.latitude is not None and office.longitude is not None:
            node["geo"] = {"@type": "GeoCoordinates", "latitude": float(office.latitude), "longitude": float(office.longitude)}
            node["hasMap"] = f"https://www.google.com/maps/search/?api=1&query={office.latitude},{office.longitude}"
        if office.is_hq:
            node["areaServed"] = [{"@type": "Country", "name": c} for c in country_names]
        nodes.append(node)
    nodes.append({
        "@type": "WebSite",
        "@id": base + "/#website",
        "url": base + "/",
        "name": site.short_name,
        "alternateName": site.company_name,
        "inLanguage": langs,
        "publisher": {"@id": org_id},
    })
    return nodes


def breadcrumb_node(request, crumbs):
    base = _base(request)
    items = [{"@type": "ListItem", "position": 1, "name": gettext("Home"), "item": base + reverse("website:home")}]
    for i, (label, url) in enumerate(crumbs, start=2):
        items.append({"@type": "ListItem", "position": i, "name": gettext(str(label)),
                      "item": _abs(request, url) if url else base + request.path})
    return {"@type": "BreadcrumbList", "@id": base + request.path + "#breadcrumb", "itemListElement": items}


def _text(*parts):
    return "\n\n".join(p.strip() for p in parts if p and p.strip())


EMPLOYMENT = {"full_time": "FULL_TIME", "part_time": "PART_TIME", "contract": "CONTRACTOR",
              "internship": "INTERN", "attachment": "INTERN"}


def page_nodes(request, context, site):
    from apps.website.templatetags.site_tags import tr

    base = _base(request)
    org_ref = {"@id": base + "/#organization"}
    url = base + request.path
    lang = "sw" if (get_language() or "").startswith("sw") else "en"
    nodes = []

    category = context.get("category")
    if category is not None and hasattr(category, "services") and hasattr(category, "line"):
        services = context.get("services") or []
        nodes.append({
            "@type": "Service", "@id": url + "#service", "url": url,
            "name": tr(category, "name"),
            "serviceType": tr(category, "name"),
            "description": tr(category, "short_description"),
            "image": _abs(request, category.image.url) if category.image else "",
            "provider": org_ref,
            "areaServed": [{"@type": "Country", "name": "Kenya"}, {"@type": "Country", "name": "Nigeria"}],
            "hasOfferCatalog": {
                "@type": "OfferCatalog", "name": tr(category, "name"),
                "itemListElement": [{"@type": "Offer", "itemOffered": {"@type": "Service", "name": s.name,
                                                                       "description": s.description}} for s in services],
            } if services else "",
        })

    grouped = context.get("grouped_faqs")
    if grouped:
        qa = [{"@type": "Question", "name": tr(f, "question"),
               "acceptedAnswer": {"@type": "Answer", "text": tr(f, "answer")}} for _, items in grouped for f in items]
        if qa:
            nodes.append({"@type": "FAQPage", "@id": url + "#faq", "url": url, "mainEntity": qa})

    vacancy = context.get("vacancy")
    if vacancy is not None and getattr(vacancy, "is_open", False):
        from apps.core.utils import split_lines
        desc = _text(vacancy.description,
                     ("Responsibilities:\n" + "\n".join(split_lines(vacancy.responsibilities))) if vacancy.responsibilities else "",
                     ("Requirements:\n" + "\n".join(split_lines(vacancy.requirements))) if vacancy.requirements else "")
        nodes.append({
            "@type": "JobPosting", "@id": url + "#job", "url": url,
            "title": vacancy.title,
            "description": "<p>" + desc.replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>",
            "datePosted": vacancy.created_at.date().isoformat(),
            "validThrough": f"{vacancy.deadline.isoformat()}T23:59:59+03:00" if vacancy.deadline else "",
            "employmentType": EMPLOYMENT.get(vacancy.employment_type, "OTHER"),
            "identifier": {"@type": "PropertyValue", "name": site.short_name, "value": vacancy.slug},
            "hiringOrganization": {"@type": "Organization", "name": site.company_name, "sameAs": base + "/",
                                   "logo": _abs(request, static("images/logo.png"))},
            "jobLocation": {"@type": "Place", "address": {"@type": "PostalAddress",
                                                          "addressLocality": vacancy.work_location,
                                                          "addressCountry": vacancy.country.code}},
            "directApply": True,
            "industry": "Electrical and plumbing services",
        })

    post = context.get("post")
    if post is not None and hasattr(post, "published_at"):
        author = post.author.get_full_name() if post.author_id and post.author.get_full_name() else ""
        nodes.append({
            "@type": "BlogPosting", "@id": url + "#article", "url": url,
            "mainEntityOfPage": url,
            "headline": post.title[:110],
            "description": post.excerpt,
            "image": _abs(request, post.cover_image.url) if post.cover_image else _abs(request, static("images/og-default.png")),
            "datePublished": post.published_at.isoformat(),
            "dateModified": post.updated_at.isoformat(),
            "author": {"@type": "Person", "name": author} if author else org_ref,
            "publisher": org_ref,
            "inLanguage": lang,
            "articleSection": post.get_category_display(),
        })

    project = context.get("project")
    if project is not None and hasattr(project, "display_image"):
        img = project.display_image
        nodes.append({
            "@type": "CreativeWork", "@id": url + "#project", "url": url,
            "name": project.title,
            "description": getattr(project, "summary", "") or (getattr(project, "description", "") or "")[:300],
            "image": _abs(request, img.url) if img else "",
            "creator": org_ref,
            "locationCreated": {"@type": "Place", "name": str(getattr(project, "location", "") or "")},
        })
    return nodes


def schema_for(context):
    """The whole JSON-LD @graph for this page, ready to drop into a <script> tag."""
    request = context.get("request")
    if request is None:
        return ""
    site = context.get("site")
    offices = context.get("offices") or []
    countries = context.get("countries") or []
    graph = organization_nodes(request, site, offices, countries)
    crumbs = context.get("crumbs")
    if crumbs and not context.get("schema"):   # town pages carry their own breadcrumb
        graph.append(breadcrumb_node(request, crumbs))
    graph += page_nodes(request, context, site)
    return json_for_script({"@context": "https://schema.org", "@graph": _clean(graph)})


def canonical_url(request):
    """This page's address without tracking parameters; keeps ?page=N (each list page is its own page)
    and ?category= on the tips list."""
    from urllib.parse import urlencode
    keep = {k: request.GET[k] for k in ("page", "category") if request.GET.get(k) and request.GET[k] != "1"}
    url = f"{_base(request)}{request.path}"
    return url + ("?" + urlencode(keep) if keep else "")


def verification_tags():
    return {
        "google": getattr(settings, "GOOGLE_SITE_VERIFICATION", ""),
        "bing": getattr(settings, "BING_SITE_VERIFICATION", ""),
    }
