from django.utils.translation import gettext_lazy as _
from django.urls import reverse
from itertools import groupby

from django.contrib import messages
from django.db import transaction
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from apps.accounts.models import Role
from apps.core.models import CoreValue, CountryConfiguration, WebsiteSetting
from apps.core.utils import get_client_ip, is_rate_limited, send_templated_email
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles
from apps.projects.models import Project
from apps.services.models import ServiceCategory

from .forms import ContactForm
from .models import Accreditation, ClientLogo, CompanyStat
from .models import FAQ, Industry, LegalPage, Testimonial

WHY_CHOOSE_US = [
    ("people", _("Skilled technical personnel"), _("Electrical and plumbing work carried out by trained, competent technicians.")),
    ("award", _("Quality workmanship"), _("Installations completed neatly, to specification and with quality materials.")),
    ("shield-check", _("Safety-focused operations"), _("Safe work practices on every site, for our team, your people and your property.")),
    ("calendar-check", _("Reliable project execution"), _("Clear scheduling and communication from site assessment to handover.")),
    ("file-earmark-text", _("Transparent quotations"), _("Itemised quotations so you know exactly what you are paying for.")),
    ("headset", _("Customer-focused service"), _("Responsive support and honest advice tailored to your site and budget.")),
]

PROCESS_STEPS = [
    (_("Client enquiry"), _("Share your requirements through our quote form, phone or WhatsApp.")),
    (_("Site assessment"), _("We visit to understand site conditions, existing installations and constraints.")),
    (_("Technical evaluation"), _("Our team defines the technical scope, materials and method of work.")),
    (_("Quotation"), _("You receive a clear, itemised quotation for review.")),
    (_("Approval & scheduling"), _("Once approved, we agree a schedule and mobilise resources.")),
    (_("Project execution"), _("Installation is carried out safely, with progress updates.")),
    (_("Inspection & handover"), _("Works are tested, inspected and handed over with guidance.")),
]


def home(request):
    return render(
        request,
        "website/home.html",
        {
            "categories": ServiceCategory.objects.active().prefetch_related("services"),
            "industries": Industry.objects.published(),
            "featured_projects": Project.objects.featured()[:6],
            "testimonials": Testimonial.public()[:3],
            "stats": CompanyStat.objects.published(),
            "client_logos": ClientLogo.public(),
            "accreditations": Accreditation.public(),
            "why_choose_us": WHY_CHOOSE_US,
            "process_steps": PROCESS_STEPS,
        },
    )


def about(request):
    from .models import TeamMember
    return render(
        request,
        "website/about.html",
        {"core_values": CoreValue.objects.filter(is_active=True), "why_choose_us": WHY_CHOOSE_US,
         **_founding_team(),
         "accreditations": Accreditation.public(),
         "crumbs": [("About Us", None)]},
    )


def _founding_team():
    from .models import TeamMember
    G = TeamMember.Group
    people = list(TeamMember.objects.published().filter(group__in=TeamMember.FOUNDING_GROUPS))
    founders = [m for m in people if m.group == G.FOUNDER][:1] + [m for m in people if m.group == G.CO_FOUNDER][:2]
    company = next((m for m in people if m.group == G.COMPANY), None)
    return {"founders": founders, "founding_company": company}


def team(request):
    from .models import TeamMember
    ctx = _founding_team()
    ctx.update({
        "members": TeamMember.objects.published().filter(group=TeamMember.Group.TEAM)[:TeamMember.SLOTS[TeamMember.Group.TEAM]],
        "crumbs": [("About Us", reverse("website:about")), ("Our team", None)],
    })
    return render(request, "website/team.html", ctx)


def industries(request):
    return render(
        request,
        "website/industries.html",
        {"industries": Industry.objects.published(), "categories": ServiceCategory.objects.active(),
         "crumbs": [("Industries", None)]},
    )


@require_http_methods(["GET", "POST"])
def contact(request):
    if request.method == "POST":
        form = ContactForm(request.POST)
        if is_rate_limited(request, "contact"):
            messages.error(request, _("Too many messages from your network. Please try again later."))
        elif form.is_valid():
            msg = form.save(commit=False)
            msg.consent_given = True
            msg.ip_address = get_client_ip(request) or None
            msg.save()

            def _after():
                notify_roles(
                    [Role.SALES],
                    category=Notification.Category.CONTACT,
                    title=f"Contact message: {msg.subject}"[:200],
                    message=f"From {msg.full_name} <{msg.email}>",
                )
                site = WebsiteSetting.load()
                if site.notification_email_list:
                    send_templated_email(
                        f"[Contact] {msg.subject}", "emails/contact_staff_alert.html", {"msg": msg},
                        site.notification_email_list, reply_to=[msg.email],
                    )

            transaction.on_commit(_after)
            messages.success(request, _("Thank you. Your message has been received and our team will respond shortly."))
            return redirect("website:contact")
        else:
            messages.error(request, _("Please correct the highlighted fields."))
    else:
        form = ContactForm()
    country_contacts = CountryConfiguration.objects.active()
    return render(request, "website/contact.html", {"form": form, "country_contacts": country_contacts, "crumbs": [("Contact Us", None)]})


def faq(request):
    faqs = FAQ.objects.published()
    grouped = [(cat, list(items)) for cat, items in groupby(faqs, key=lambda f: f.category)]
    return render(request, "website/faq.html", {"grouped_faqs": grouped, "crumbs": [("FAQs", None)]})


def legal_page(request, kind):
    page = get_object_or_404(LegalPage, kind=kind)
    title = page.title
    if request.LANGUAGE_CODE == "sw" and page.title == dict(LegalPage.Kind.choices).get(kind):
        title = LEGAL_TITLES_SW.get(kind, title)  # the owner's own title is never replaced
    return render(request, "website/legal.html", {"page": page, "title": title, "crumbs": [(title, None)]})


# The policies are written in English; the Kiswahili page keeps the English text under a Kiswahili title.
LEGAL_TITLES_SW = {"privacy": "Sera ya Faragha", "terms": "Sheria na Masharti", "cookies": "Sera ya Vidakuzi",
                   "refund": "Sera ya Kurejesha Pesa"}
