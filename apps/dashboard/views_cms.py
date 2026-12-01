"""Website content management and careers management (Phase 5)."""
from django.contrib import messages
from django.core.cache import cache
from django.db.models import Count
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.permissions import Perm, dashboard_required
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.careers.models import JobApplication, JobVacancy
from apps.core.files import serve_private_file
from apps.core.models import CoreValue, CountryConfiguration, WebsiteSetting
from apps.core.utils import send_templated_email
from apps.projects.models import Project
from apps.services.models import ServiceCategory
from apps.core.models import Office
from apps.blog.models import Post
from apps.website.models import Accreditation, ClientLogo, CompanyStat
from apps.website.models import FAQ, ContactMessage, Industry, LegalPage, PageHero, TeamMember, Testimonial
from apps.network.models import PriceGuide, RateRule

from .forms_cms import (SITE_SECTIONS, AccreditationForm, PostForm, ApplicationReviewForm, ClientLogoForm, CompanyStatForm, CoreValueForm,
                        OfficeForm, PageHeroForm, TeamMemberForm, CountryContactForm, FAQForm, GalleryImageForm,
                        IndustryForm, LegalPageForm, PriceGuideForm, RateRuleForm, ServiceCategoryForm, ServiceItemFormSet,
                        TestimonialForm, VacancyForm, site_section_form)
from .forms_helpers import render_form
from .listing import Filter, build_list

CMS = [("Content", "dashboard:content")]


def _crumbs(*extra):
    return [("Website content", reverse("dashboard:content")), *extra]


def _changed(request, obj, what):
    log_action(AuditLog.Action.CONTENT_CHANGED, request=request, obj=obj, details={"section": what})
    cache.delete("core.nav_services")


@dashboard_required(Perm.MANAGE_CONTENT)
def content_home(request):
    return render(request, "dashboard/content/home.html", {
        "sections": [(k, v[0]) for k, v in SITE_SECTIONS.items()],
        "countries": CountryConfiguration.objects.all(),
        "services": ServiceCategory.objects.all(),
        "counts": {
            "industries": Industry.objects.count(), "faqs": FAQ.objects.count(), "testimonials": Testimonial.objects.count(),
            "values": CoreValue.objects.count(), "team": TeamMember.objects.count(), "heroes": PageHero.objects.count(), "offices": Office.objects.count(), "prices": PriceGuide.objects.count(), "rates": RateRule.objects.count(), "stats": CompanyStat.objects.count(), "posts": Post.objects.count(),
            "logos": ClientLogo.objects.count(), "accreditations": Accreditation.objects.count(), "public_projects": Project.objects.public().count(),
            "unread_messages": ContactMessage.objects.filter(is_read=False).count(),
        },
        "legal": LegalPage.objects.all(),
        "crumbs": [("Website content", None)],
    })


@dashboard_required(Perm.MANAGE_CONTENT)
def content_site(request, section):
    if section not in SITE_SECTIONS:
        raise Http404
    title, _ = SITE_SECTIONS[section]
    site = WebsiteSetting.load()
    site = WebsiteSetting.objects.get(pk=site.pk)  # fresh instance, not the cached one
    Form = site_section_form(section)
    form = Form(request.POST or None, request.FILES or None, instance=site)
    if request.method == "POST" and form.is_valid():
        form.save()
        _changed(request, site, section)
        messages.success(request, f"{title} updated. Changes are live on the website.")
        return redirect("dashboard:content")
    return render_form(request, form, title=title, cancel_url=reverse("dashboard:content"), crumbs=_crumbs((title, None)),
                       fieldsets=[(None, list(form.fields))], intro="Images: JPG, PNG or WEBP up to 5 MB. Tick 'Clear' to delete an image.")


@dashboard_required(Perm.MANAGE_CONTENT)
def content_country(request, code):
    c = get_object_or_404(CountryConfiguration, code=code.upper())
    form = CountryContactForm(request.POST or None, instance=c)
    if request.method == "POST" and form.is_valid():
        form.save()
        _changed(request, c, "country contact & tax")
        messages.success(request, f"{c.name} contact details and tax settings saved.")
        return redirect("dashboard:content")
    return render_form(request, form, title=f"{c.name}: contact & tax", cancel_url=reverse("dashboard:content"),
                       crumbs=_crumbs((c.name, None)),
                       intro="The tax rate is used as the default on new quotations and invoices for this country.",
                       fieldsets=[("Office & contact", ["office_label", "office_established", "address", "phone", "phone_secondary", "email",
                                                        "whatsapp", "operating_hours", "map_embed_url"]),
                                  ("Tax", ["tax_label", "default_tax_rate"])])


@dashboard_required(Perm.MANAGE_CONTENT)
def content_service(request, pk):
    cat = get_object_or_404(ServiceCategory, pk=pk)
    form = ServiceCategoryForm(request.POST or None, request.FILES or None, instance=cat)
    formset = ServiceItemFormSet(request.POST or None, instance=cat, prefix="svc")
    if request.method == "POST" and form.is_valid() and formset.is_valid():
        form.save()
        formset.save()
        _changed(request, cat, "service line")
        messages.success(request, f"{cat.name} saved.")
        return redirect("dashboard:content")
    return render(request, "dashboard/content/service_form.html", {
        "form": form, "formset": formset, "cat": cat, "page_title": cat.name,
        "crumbs": _crumbs((cat.short_title, None)),
    })


# ---- simple CRUD collections (industries, FAQs, testimonials, values) ----
COLLECTIONS = {
    "industries": (Industry, IndustryForm, "Industries", "name", ["name", "summary", "is_published"]),
    "faqs": (FAQ, FAQForm, "FAQs", "question", ["question", "category", "is_published"]),
    "testimonials": (Testimonial, TestimonialForm, "Testimonials", "client_name", ["client_name", "organisation", "is_published"]),
    "values": (CoreValue, CoreValueForm, "Core values", "title", ["title", "is_active"]),
    "team": (TeamMember, TeamMemberForm, "Our team", "full_name", ["role", "group", "phone", "is_published"]),
    "heroes": (PageHero, PageHeroForm, "Page hero pictures", "page", ["page"]),
    "offices": (Office, OfficeForm, "Offices & branches", "name", ["kind", "town", "is_published"]),
    "posts": (Post, PostForm, "Tips & articles", "title", ["category", "is_published"]),
    "stats": (CompanyStat, CompanyStatForm, "Homepage numbers", "label", ["value", "is_published"]),
    "logos": (ClientLogo, ClientLogoForm, "Client logos", "name", ["is_published"]),
    "accreditations": (Accreditation, AccreditationForm, "Licences & accreditations", "name", ["issuer", "is_published"]),
    "prices": (PriceGuide, PriceGuideForm, "Price guide", "task", ["country", "service_type", "price_range", "is_published"]),
    "rates": (RateRule, RateRuleForm, "Night & weekend rates", "name", ["percent", "days_display", "hours_display", "is_active"]),
}


@dashboard_required(Perm.MANAGE_CONTENT)
def content_collection(request, kind):
    if kind not in COLLECTIONS:
        raise Http404
    model, _, title, _, cols = COLLECTIONS[kind]
    return render(request, "dashboard/content/collection.html", {
        "items": model.objects.all(), "kind": kind, "page_title": title, "cols": cols,
        "slot_usage": model.slot_usage() if hasattr(model, "slot_usage") else None,
        "crumbs": _crumbs((title, None)),
    })


@require_POST
@dashboard_required(Perm.MANAGE_CONTENT)
def content_prices_publish(request):
    """Show (or hide) every price in the guide at once."""
    show = request.POST.get("show") == "1"
    n = PriceGuide.objects.update(is_published=show)
    log_action(AuditLog.Action.CONTENT_CHANGED, request=request, details={"section": "prices", "published": show, "count": n})
    messages.success(request, f"{n} prices are now {'shown on the website' if show else 'hidden'}.")
    return redirect("dashboard:content_collection", kind="prices")


@dashboard_required(Perm.MANAGE_CONTENT)
def content_collection_form(request, kind, pk=None):
    if kind not in COLLECTIONS:
        raise Http404
    model, Form, title, label_field, _ = COLLECTIONS[kind]
    obj = get_object_or_404(model, pk=pk) if pk else None
    form = Form(request.POST or None, request.FILES or None, instance=obj)
    if request.method == "POST":
        if "delete" in request.POST and obj:
            log_action(AuditLog.Action.DELETED, request=request, obj=obj, details={"section": kind})
            obj.delete()
            messages.success(request, f"Deleted from {title}.")
            return redirect("dashboard:content_collection", kind=kind)
        if form.is_valid():
            o = form.save()
            _changed(request, o, kind)
            messages.success(request, f"{title}: saved “{getattr(o, label_field)}”.")
            return redirect("dashboard:content_collection", kind=kind)
    name = getattr(obj, label_field) if obj else f"Add to {title.lower()}"
    return render_form(request, form, title=str(name)[:80], cancel_url=reverse("dashboard:content_collection", args=[kind]),
                       crumbs=_crumbs((title, reverse("dashboard:content_collection", args=[kind])), (str(name)[:40], None)),
                       fieldsets=[(None, list(form.fields))], template="dashboard/content/collection_form.html",
                       extra={"obj": obj})


@dashboard_required(Perm.MANAGE_CONTENT)
def content_legal(request, kind):
    page = get_object_or_404(LegalPage, kind=kind)
    form = LegalPageForm(request.POST or None, instance=page)
    if request.method == "POST" and form.is_valid():
        form.save()
        _changed(request, page, "legal page")
        messages.success(request, f"{page.title} updated.")
        return redirect("dashboard:content")
    return render_form(request, form, title=page.title, cancel_url=reverse("dashboard:content"), crumbs=_crumbs((page.title, None)),
                       intro="Blank lines start new paragraphs; lines starting with '## ' become headings; lines starting with '- ' become bullet points.",
                       fieldsets=[(None, ["title", "effective_date", "body"])])


@dashboard_required(Perm.MANAGE_CONTENT, Perm.MANAGE_PROJECTS)
def content_gallery(request, public_id):
    p = get_object_or_404(Project, public_id=public_id, is_archived=False)
    form = GalleryImageForm(request.POST or None, request.FILES or None)
    if request.method == "POST":
        if "delete" in request.POST:
            img = get_object_or_404(p.images, pk=request.POST["delete"])
            img.image.delete(save=False)
            img.delete()
            messages.success(request, "Photo deleted.")
            return redirect("dashboard:content_gallery", public_id=public_id)
        if "toggle" in request.POST:
            img = get_object_or_404(p.images, pk=request.POST["toggle"])
            img.is_public = not img.is_public
            img.save(update_fields=["is_public", "updated_at"])
            return redirect("dashboard:content_gallery", public_id=public_id)
        if form.is_valid():
            img = form.save(commit=False)
            img.project, img.uploaded_by = p, request.user
            img.save()
            messages.success(request, "Photo uploaded.")
            return redirect("dashboard:content_gallery", public_id=public_id)
    return render(request, "dashboard/content/gallery.html", {
        "p": p, "form": form, "images": p.images.all(), "page_title": f"Photos: {p.reference}",
        "crumbs": [("Projects", reverse("dashboard:projects")), (p.reference, reverse("dashboard:projects_detail", args=[p.public_id])), ("Photos", None)],
    })


@dashboard_required(Perm.MANAGE_CONTENT, Perm.MANAGE_ENQUIRIES)
def contact_messages(request):
    qs, page, ctx = build_list(request, ContactMessage.objects.all(), search_fields=["full_name", "email", "subject", "message"],
                               filters=[Filter("read", "Read", "is_read", [("False", "Unread"), ("True", "Read")], "All")])
    if request.method == "POST" and request.POST.get("mark"):
        ContactMessage.objects.filter(pk=request.POST["mark"]).update(is_read=True)
        return redirect(request.get_full_path())
    ctx.update({"page_title": "Contact messages", "page_intro": "Messages sent through the website contact form.",
                "empty_icon": "envelope", "empty_title": "No messages", "empty_text": "Messages from the contact page appear here.",
                "search_placeholder": "Name, email or text", "crumbs": [("Contact messages", None)]})
    return render(request, "dashboard/content/messages.html", ctx)


# ===================================================================== careers management
@dashboard_required(Perm.MANAGE_CAREERS)
def vacancy_list(request):
    qs = JobVacancy.objects.filter(is_archived=False).select_related("country").annotate(n_apps=Count("applications"))
    qs, page, ctx = build_list(request, qs, search_fields=["title", "department", "work_location"],
                               filters=[Filter("published", "Published", "is_published", [("True", "Published"), ("False", "Hidden")], "All")],
                               order=["-created_at"])
    ctx.update({"page_title": "Careers", "page_intro": "Job vacancies and the applications received for each.",
                "create_url": reverse("dashboard:careers_create"), "create_label": "New vacancy", "empty_icon": "briefcase",
                "empty_title": "No vacancies", "empty_text": "Published vacancies appear on the public Careers page.",
                "today": timezone.localdate(), "crumbs": [("Careers", None)]})
    return render(request, "dashboard/careers/list.html", ctx)


@dashboard_required(Perm.MANAGE_CAREERS)
def vacancy_form(request, pk=None):
    v = get_object_or_404(JobVacancy, pk=pk, is_archived=False) if pk else None
    form = VacancyForm(request.POST or None, instance=v)
    if request.method == "POST" and form.is_valid():
        o = form.save()
        log_action(AuditLog.Action.CONTENT_CHANGED, request=request, obj=o, details={"section": "vacancy"})
        messages.success(request, f"Vacancy “{o.title}” saved{' and published' if o.is_published else ''}.")
        return redirect("dashboard:careers_applications", pk=o.pk)
    title = f"Edit {v.title}" if v else "New vacancy"
    return render_form(request, form, title=title, cancel_url=reverse("dashboard:careers"), crumbs=[("Careers", reverse("dashboard:careers")), (title, None)],
                       fieldsets=[("Role", ["title", "department", "employment_type", "country", "work_location", "deadline", "is_published"]),
                                  ("Description", ["summary", "description", "responsibilities", "requirements"])])


@dashboard_required(Perm.MANAGE_CAREERS)
def application_list(request, pk):
    v = get_object_or_404(JobVacancy, pk=pk)
    qs, page, ctx = build_list(request, v.applications.filter(is_archived=False), search_fields=["full_name", "email", "reference"],
                               filters=[Filter("status", "Status", "status", JobApplication.Status.choices, "All statuses")])
    ctx.update({"v": v, "page_title": v.title, "page_intro": f"{v.applications.count()} application(s) received.",
                "empty_icon": "person-lines-fill", "empty_title": "No applications yet",
                "empty_text": "Applications submitted on the website appear here.",
                "crumbs": [("Careers", reverse("dashboard:careers")), (v.title, None)]})
    return render(request, "dashboard/careers/applications.html", ctx)


@dashboard_required(Perm.MANAGE_CAREERS)
def application_detail(request, public_id):
    a = get_object_or_404(JobApplication.objects.select_related("vacancy"), public_id=public_id)
    old = a.status
    form = ApplicationReviewForm(request.POST or None, instance=a)
    if request.method == "POST" and form.is_valid():
        a = form.save(commit=False)
        a.reviewed_by = request.user
        a.save()
        if old != a.status:
            log_action(AuditLog.Action.STATUS_CHANGED, request=request, obj=a, details={"from": old, "to": a.status})
            if a.status in (JobApplication.Status.SHORTLISTED, JobApplication.Status.REJECTED) and request.POST.get("notify") == "1":
                send_templated_email(f"Your application — {a.vacancy.title}", "emails/application_decision.html",
                                     {"application": a}, a.email)
        messages.success(request, "Application updated.")
        return redirect("dashboard:careers_application", public_id=public_id)
    return render(request, "dashboard/careers/application_detail.html", {
        "a": a, "form": form,
        "crumbs": [("Careers", reverse("dashboard:careers")), (a.vacancy.title, reverse("dashboard:careers_applications", args=[a.vacancy_id])), (a.full_name, None)],
    })


@dashboard_required(Perm.MANAGE_CAREERS)
def application_cv(request, public_id):
    a = get_object_or_404(JobApplication, public_id=public_id)
    return serve_private_file(request, a.cv, a.cv_original_name or f"{a.reference}-cv", obj=a)


@require_POST
@dashboard_required(Perm.MANAGE_CAREERS)
def vacancy_archive(request, pk):
    v = get_object_or_404(JobVacancy, pk=pk)
    v.is_archived, v.is_published, v.archived_at = True, False, timezone.now()
    v.save(update_fields=["is_archived", "is_published", "archived_at", "updated_at"])
    log_action(AuditLog.Action.ARCHIVED, request=request, obj=v)
    messages.success(request, "Vacancy archived and removed from the website.")
    return redirect("dashboard:careers")


_ = CMS
