"""Google review requests.

Google's review policy forbids "selectively soliciting positive reviews", so the Google link goes to
EVERY customer of a paid, completed job (in the review email, on the thank-you page and on the job card),
whatever rating they gave. Asking only happy customers can get all of a business's Google reviews removed.
"""
from urllib.parse import urlsplit

from django.core import signing
from django.urls import reverse

GOOGLE_HOSTS = ("g.page", "google.com", "www.google.com", "search.google.com", "maps.google.com", "maps.app.goo.gl",
                "goo.gl", "business.google.com")


def valid_google_review_url(url):
    try:
        p = urlsplit(url)
    except ValueError:
        return False
    host = (p.hostname or "").lower()
    return p.scheme == "https" and (host in GOOGLE_HOSTS or host.endswith(".google.com"))


def office_for_job(job):
    """The published office with a Google review link nearest to the job (falls back to the head office)."""
    from apps.core.models import Office
    from .models import haversine_km
    offices = [o for o in Office.objects.filter(is_published=True).exclude(google_review_url="")
               if valid_google_review_url(o.google_review_url)]
    if not offices:
        return None
    try:
        lat, lng, _pin = job.site_point
    except Exception:  # noqa: BLE001
        lat = lng = None
    located = [o for o in offices if o.latitude is not None and o.longitude is not None]
    if lat is not None and located:
        return min(located, key=lambda o: haversine_km((lat, lng), (float(o.latitude), float(o.longitude))))
    return next((o for o in offices if o.is_hq), offices[0])


def eligible(job):
    from .models import FieldJob
    return bool(job.status in (FieldJob.Status.COMPLETED, FieldJob.Status.CONFIRMED) and job.invoice_id
                and job.invoice.status == "paid")


def google_link(job, source="email", absolute=False):
    """Our tracked link that records the click and forwards to Google, or None if no office has a link."""
    if not eligible(job) or office_for_job(job) is None:
        return None
    token = signing.dumps(str(job.public_id), salt="job-review")
    url = reverse("network:google_review", args=[token]) + f"?s={source}"
    if absolute:
        from django.conf import settings
        url = settings.SITE_URL.rstrip("/") + url
    return url
