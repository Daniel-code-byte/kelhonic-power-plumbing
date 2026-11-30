import re

from django import template
from django.urls import NoReverseMatch, reverse

register = template.Library()


@register.simple_tag
def abs_static(path):
    """Absolute URL to a static file (for emails, which can't resolve relative paths)."""
    from django.conf import settings
    from django.templatetags.static import static
    url = static(path)
    return url if url.startswith("http") else settings.SITE_URL.rstrip("/") + url


@register.simple_tag(takes_context=True)
def nav_active(context, *names):
    """Return 'active' if the current URL name / namespace matches."""
    match = getattr(context.get("request"), "resolver_match", None)
    if not match:
        return ""
    for name in names:
        if name == match.view_name or (name.endswith(":") and match.namespace == name[:-1]):
            return "active"
    return ""


@register.simple_tag(takes_context=True)
def query_replace(context, **kwargs):
    """Rebuild the current query string with some keys replaced (for pagination + filters)."""
    q = context["request"].GET.copy()
    for k, v in kwargs.items():
        if v in (None, ""):
            q.pop(k, None)
        else:
            q[k] = v
    return q.urlencode()


@register.filter
def whatsapp_link(number):
    digits = "".join(c for c in str(number or "") if c.isdigit())
    return f"https://wa.me/{digits}" if digits else ""


@register.filter
def tel_link(number):
    cleaned = "".join(c for c in str(number or "") if c.isdigit() or c == "+")
    return f"tel:{cleaned}" if cleaned else ""


@register.simple_tag
def url_or_empty(name, *args):
    try:
        return reverse(name, args=args)
    except NoReverseMatch:
        return ""


@register.simple_tag
def hero_url(page, image=None):
    """Hero background URL: an explicit image (e.g. a project photo) > the uploaded page picture > the built-in default."""
    from django.templatetags.static import static
    if image:
        try:
            return image.url
        except Exception:
            pass
    from apps.website.models import PageHero
    hero = PageHero.objects.filter(page=page or "legal").only("image").first()
    if hero and hero.image:
        try:
            return hero.image.url
        except Exception:
            pass
    return static(f"images/hero/{page or 'legal'}.jpg")


# --- Language helpers -------------------------------------------------------
@register.simple_tag(takes_context=True)
def lang_url(context, lang_code):
    """The current page's address in another language (falls back to that language's home)."""
    from django.urls import translate_url
    request = context.get("request")
    home = "/sw/" if lang_code == "sw" else "/"
    if request is None:
        return home
    current = getattr(request, "LANGUAGE_CODE", "en-gb")
    if current == lang_code:
        return request.path
    url = translate_url(request.path, lang_code)
    return home if url == request.path else url


@register.filter
def tr(obj, field):
    """obj|tr:"name" -> obj.name_sw when the page is in Kiswahili and it is filled in, else obj.name."""
    from django.utils.translation import get_language
    if obj is None:
        return ""
    if (get_language() or "").startswith("sw"):
        val = getattr(obj, f"{field}_sw", "")
        if val:
            return val
    return getattr(obj, field, "")


_EMAIL_RE = re.compile(r"(?<![\w.+-])([\w.+-]+@[\w-]+(?:\.[\w-]+)+)")
_PHONE_RE = re.compile(r"(?<![\w/+])((?:\+?254|\+?234|0)[\s-]?[1789]\d{2}[\s-]?\d{3}[\s-]?\d{3,4})(?!\w)")
_URL_RE = re.compile(r"(?<![\w\"'=/])((?:https://|/)(?:[\w-]+/)+)(?=[\s.,;:)]|$)")


@register.filter(needs_autoescape=True)
def contact_links(text, autoescape=True):
    """Escape text, then make email addresses, phone numbers and site paths (/privacy/request/) clickable."""
    from django.utils.html import conditional_escape
    from django.utils.safestring import mark_safe
    out = conditional_escape(text) if autoescape else str(text)
    out = _EMAIL_RE.sub(lambda m: f'<a href="mailto:{m.group(1)}">{m.group(1)}</a>', str(out))
    out = _PHONE_RE.sub(lambda m: f'<a href="tel:{re.sub(r"[^0-9+]", "", m.group(1))}">{m.group(1)}</a>', out)
    out = _URL_RE.sub(lambda m: f'<a href="{m.group(1)}">{m.group(1)}</a>', out)
    return mark_safe(out)  # noqa: S308 - input escaped above; only our own anchors added


@register.simple_tag(takes_context=True)
def seo_schema(context):
    """The page's JSON-LD @graph (company, offices, website, breadcrumb, page item)."""
    from apps.website.seo import schema_for
    return schema_for(context.flatten())


@register.simple_tag(takes_context=True)
def canonical_url(context):
    from apps.website.seo import canonical_url as build
    request = context.get("request")
    return build(request) if request else ""


@register.simple_tag
def site_verification(engine):
    from apps.website.seo import verification_tags
    return verification_tags().get(engine, "")
