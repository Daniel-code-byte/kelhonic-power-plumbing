"""Public pages: Find a Technician, profiles, receipt check, payment reports and reviews."""
import json
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from django.contrib import messages
from django.core import signing
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.translation import gettext as _
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from apps.core.models import CountryConfiguration, WebsiteSetting
from apps.core.utils import get_client_ip, is_rate_limited

from . import services
from .forms import PaymentReportForm, ReviewForm
from .models import FieldJob, Professional, Region, Review, Town

TRADES = ("electrician", "plumber")


def _float(v):
    try:
        f = float(v)
        return f if -90 <= f <= 180 else None
    except (TypeError, ValueError):
        return None


def _places_json():
    regions = {}
    for r in Region.objects.select_related("country").order_by("name"):
        regions.setdefault(r.country.code, []).append({"id": r.pk, "name": r.name})
    towns = {}
    for t in Town.objects.order_by("name").values("id", "name", "region_id", "is_neighbourhood"):
        towns.setdefault(t["region_id"], []).append({"id": t["id"], "name": t["name"], "n": t["is_neighbourhood"]})
    return {"regions": regions, "towns": towns}


def find(request):
    site = WebsiteSetting.load()
    trade = request.GET.get("trade", "")
    trade = trade if trade in TRADES else ""
    countries = list(CountryConfiguration.objects.filter(code__in=["KE", "NG"]).order_by("name"))
    country_code = request.GET.get("country", "KE").upper()
    country = next((c for c in countries if c.code == country_code), countries[0] if countries else None)
    status = request.GET.get("status", "")
    status = status if status in ("available", "busy") else ""
    try:
        radius = int(request.GET.get("radius", 20))
    except ValueError:
        radius = 20
    radius = min(max(radius, 1), site.max_search_radius_km)

    lat, lng = _float(request.GET.get("lat")), _float(request.GET.get("lng"))
    town = region = None
    place_label = ""
    if request.GET.get("town", "").isdigit():
        town = Town.objects.select_related("region__country").filter(pk=request.GET["town"]).first()
    if request.GET.get("region", "").isdigit():
        region = Region.objects.select_related("country").filter(pk=request.GET["region"]).first()
    q = request.GET.get("q", "").strip()[:80]
    if not town and q:
        qs = Town.objects.select_related("region__country").filter(name__icontains=q)
        town = qs.filter(region__country=country).first() or qs.first()
        if not town:
            region = Region.objects.select_related("country").filter(name__icontains=q).first() or region
    point = None
    if lat is not None and lng is not None:
        point, place_label = (lat, lng), _("your location")
    elif town:
        point, place_label, country = town.point, f"{town.name}, {town.region.name}", town.region.country
        region, q = town.region, ""
    elif region:
        point, place_label, country = (float(region.latitude), float(region.longitude)), region.name, region.country

    from .models import Skill
    skills = list(Skill.objects.filter(is_active=True, professionals__isnull=False).distinct())
    if trade == "electrician":
        skills = [k for k in skills if k.trade in ("electrical", "both")]
    elif trade == "plumber":
        skills = [k for k in skills if k.trade in ("plumbing", "both")]
    skill = next((k for k in skills if str(k.pk) == request.GET.get("skill", "")), None)
    sort = request.GET.get("sort", "nearest")
    sort = sort if sort in services.SORTS else "nearest"

    places = _places_json()
    searched = bool(trade or point)
    results = services.search(profession=trade, point=point, radius_km=radius, availability=status, country=country,
                              skill=skill, sort=sort) if searched else []
    ctx = {
        "trade": trade, "countries": countries, "country": country, "status": status, "radius": radius,
        "skills": skills, "skill": skill, "sort": sort,
        "radii": [r for r in services.RADII if r <= site.max_search_radius_km], "town": town, "region": region, "q": q,
        "lat": lat, "lng": lng, "place_label": place_label, "point": point, "searched": searched, "results": results,
        "available_count": sum(1 for r in results if r["status"] == "available"),
        "map_points": services.map_payload(results), "center": list(point) if point else None,
        "places": places, "region_options": places["regions"].get(country.code, []) if country else [],
        "town_options": places["towns"].get(region.pk, []) if region else [], "hq_whatsapp": site.whatsapp_number, "hq_phone": site.primary_phone,
    }
    if town is not None and trade:
        from . import areas
        key = "electricians" if trade == "electrician" else "plumbers"
        if areas.is_covered(key, town):
            from .views_areas import town_url
            ctx["town_page_url"] = town_url(key, town)
    return render(request, "network/find.html", ctx)


def profile(request, slug):
    pro = get_object_or_404(Professional.objects.select_related("employee", "employee__country"), slug=slug)
    if not pro.is_public:
        raise Http404
    services.record_contact(request, pro, "view")
    rating, n = pro.rating()
    areas = list(pro.areas.select_related("town__region"))
    return render(request, "network/profile.html", {
        "pro": pro, "rating": rating, "review_count": n, "areas": areas,
        "credentials": [q for q in pro.verified_qualifications()], "skills": pro.skills.filter(is_active=True),
        "jobs_done": pro.completed_jobs_count(),
        "reviews": pro.reviews.filter(is_published=True)[:10], "status": pro.live_status,
        "wa_url": reverse("network:whatsapp", args=[pro.slug]),
    })


def whatsapp(request, slug):
    """Log the tap, then open WhatsApp with a message that reminds both sides payment goes to Kelhonic."""
    pro = get_object_or_404(Professional, slug=slug)
    if not pro.is_public or not pro.wa_number:
        raise Http404
    if not is_rate_limited(request, "contact_track"):
        services.record_contact(request, pro, "whatsapp")
    text = _("Hello %(name)s, I found you on Kelhonic's Find a Technician page. I need help with a job.") % {"name": pro.display_name.split()[0]}
    return redirect(f"https://wa.me/{pro.wa_number}?text={quote(text)}")


@csrf_exempt
@require_POST
def track(request, slug, kind):
    """Beacon from the Call button (tel: links can't be redirected)."""
    if kind == "call" and not is_rate_limited(request, "contact_track"):
        pro = Professional.objects.filter(slug=slug).first()
        if pro and pro.is_public:
            services.record_contact(request, pro, "call")
    return HttpResponse(status=204)


def verify(request):
    from apps.finance.services import verify_receipt
    ref = request.GET.get("ref", "").strip()[:60]
    amount = request.GET.get("amount", "").strip()[:20]
    result = None
    if ref:
        if is_rate_limited(request, "receipt_check"):
            messages.error(request, _("Too many checks from your network. Please try again later."))
        else:
            genuine, payment, reason = verify_receipt(ref, amount or None, ip=get_client_ip(request))
            result = {"genuine": genuine, "payment": payment, "reason": reason}
            if payment:
                name = payment.receipt_name or ""
                result["masked_name"] = " ".join(w[0] + "•" * max(len(w) - 1, 1) for w in name.split()) if name else ""
    return render(request, "network/verify.html", {"ref": ref, "amount": amount, "result": result,
                                                   "report_form": PaymentReportForm()})


def report_payment(request):
    if request.method == "POST":
        form = PaymentReportForm(request.POST)
        if is_rate_limited(request, "payment_report"):
            messages.error(request, _("Too many reports from your network. Please call us instead."))
        elif form.is_valid():
            r = form.save(commit=False)
            r.ip_address = get_client_ip(request)
            name = (r.technician_name or "").strip()
            if name:
                r.professional = Professional.objects.filter(display_name__iexact=name).first()
            r.save()
            from apps.accounts.models import Role
            from apps.notifications.models import Notification
            from apps.notifications.services import notify_roles
            notify_roles([Role.MANAGING_DIRECTOR, Role.OPERATIONS_MANAGER, Role.FINANCE], category=Notification.Category.PAYMENT,
                         title=f"Payment concern reported ({r.reference})", message=r.details[:200],
                         link="/dashboard/network/integrity/", email=True)
            messages.success(request, _("Thank you. Your report %(ref)s has reached Kelhonic management.") % {"ref": r.reference})
            return redirect("network:verify")
    else:
        form = PaymentReportForm(initial={"technician_name": request.GET.get("tech", "")})
    return render(request, "network/report.html", {"form": form})


def review(request, token):
    try:
        public_id = signing.loads(token, salt="job-review", max_age=60 * 60 * 24 * 90)
    except signing.BadSignature:
        raise Http404
    job = get_object_or_404(FieldJob.objects.select_related("professional", "invoice"), public_id=public_id)
    eligible = job.status in (FieldJob.Status.COMPLETED, FieldJob.Status.CONFIRMED) and job.invoice and job.invoice.status == "paid"
    done = Review.objects.filter(job=job).exists()
    form = ReviewForm(request.POST or None, initial={"reviewer_name": job.customer_name.split()[0] if job.customer_name else ""})
    if request.method == "POST" and eligible and not done and form.is_valid():
        if is_rate_limited(request, "review"):
            messages.error(request, _("Please try again later."))
        else:
            r = form.save(commit=False)
            r.job, r.professional = job, job.professional
            r.save()
            done = True
            messages.success(request, _("Thank you for your review."))
    from . import reviews as greviews
    return render(request, "network/review.html", {"job": job, "form": form, "eligible": eligible, "done": done,
                                                   "google_url": greviews.google_link(job, "thanks")})


def google_review(request, token):
    """Count the click, then send the customer to our Google Business Profile review form."""
    from . import reviews as greviews
    from .models import GoogleReviewClick
    try:
        public_id = signing.loads(token, salt="job-review", max_age=60 * 60 * 24 * 180)
    except signing.BadSignature:
        raise Http404
    job = get_object_or_404(FieldJob.objects.select_related("invoice", "town"), public_id=public_id)
    office = greviews.office_for_job(job) if greviews.eligible(job) else None
    if office is None:
        raise Http404
    source = request.GET.get("s", "email")[:20]
    if not is_rate_limited(request, "contact_track"):
        GoogleReviewClick.objects.create(job=job, office=office, source=source if source in ("email", "thanks", "jobcard") else "email")
    return redirect(office.google_review_url)
