"""Enquiries and clients."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Q
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.clients.models import Client
from apps.clients.services import client_from_enquiry, invite_to_portal
from apps.core.files import serve_private_file
from apps.core.models import CountryConfiguration
from apps.enquiries.models import Enquiry
from apps.notifications.models import Notification
from apps.notifications.services import notify_users
from apps.projects.services import project_from_enquiry
from apps.services.models import ServiceCategory

from .forms_business import ClientForm, EnquiryNoteForm, EnquiryWorkflowForm, ManualEnquiryForm
from .forms_helpers import render_form
from .listing import Filter, build_list, csv_response


# ===================================================================== enquiries
def _enquiry_list_qs():
    return Enquiry.objects.filter(is_archived=False).select_related("service", "assigned_to")


def _assignees():
    from django.contrib.auth import get_user_model

    users = get_user_model().objects.filter(assigned_enquiries__isnull=False).distinct()
    return [(u.pk, u.get_full_name() or u.username) for u in users]


ENQUIRY_FILTERS = [
    Filter("status", "Status", "status", Enquiry.Status.choices, "All statuses"),
    Filter("country", "Country", "country", Enquiry._meta.get_field("country").choices, "All countries"),
    Filter("service", "Service", "service_id", lambda: ServiceCategory.objects.values_list("id", "short_title"), "All services"),
    Filter("assigned", "Assigned", "assigned_to_id", lambda: _assignees(), "Anyone"),
]


@dashboard_required(Perm.VIEW_ENQUIRIES)
def enquiry_list(request):
    qs = _enquiry_list_qs()
    if request.GET.get("mine") == "1":
        qs = qs.filter(assigned_to=request.user)
    if request.GET.get("due") == "1":
        qs = qs.filter(follow_up_date__lte=timezone.localdate()).exclude(status__in=["won", "lost", "archived"])
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "full_name", "email", "phone", "organisation", "city"],
                               filters=ENQUIRY_FILTERS, date_field="created_at")
    counts = dict(Enquiry.objects.filter(is_archived=False).values_list("status").annotate(c=Count("id")))
    ctx.update({
        "page_title": "Enquiries", "page_intro": "Quote requests from the website and enquiries recorded by staff.",
        "export_url": reverse("dashboard:enquiries_export"),
        "create_url": reverse("dashboard:enquiries_create") if has_perm(request.user, Perm.MANAGE_ENQUIRIES) else "",
        "create_label": "Record enquiry", "search_placeholder": "Reference, name, email, phone",
        "empty_icon": "inbox", "empty_title": "No enquiries yet", "empty_text": "Quote requests submitted on the website appear here automatically.",
        "pipeline": [(v, l, counts.get(v, 0)) for v, l in Enquiry.Status.choices if v != "archived"],
        "crumbs": [("Enquiries", None)],
    })
    return render(request, "dashboard/enquiries/list.html", ctx)


@dashboard_required(Perm.VIEW_ENQUIRIES)
def enquiry_export(request):
    qs, _, _ = build_list(request, _enquiry_list_qs(), search_fields=["reference", "full_name", "email", "phone"],
                          filters=ENQUIRY_FILTERS, date_field="created_at", per_page=100000)
    rows = [(e.reference, e.created_at.strftime("%Y-%m-%d %H:%M"), e.full_name, e.organisation, e.email, e.phone,
             e.get_country_display(), e.city, e.service.name, e.get_project_type_display(), e.get_status_display(),
             e.assigned_to.get_full_name() if e.assigned_to else "", e.follow_up_date or "") for e in qs]
    return csv_response("enquiries", ["Reference", "Received", "Name", "Organisation", "Email", "Phone", "Country", "City",
                                      "Service", "Project type", "Status", "Assigned to", "Follow-up"], rows)


@dashboard_required(Perm.MANAGE_ENQUIRIES)
def enquiry_create(request):
    from apps.callcenter.models import CallbackRequest
    cb = CallbackRequest.objects.filter(public_id=request.GET.get("callback")).first() if request.GET.get("callback") else None
    initial = None
    if cb:
        initial = {"full_name": cb.full_name, "phone": cb.phone, "email": cb.email, "country": cb.country,
                   "city": cb.location, "description": cb.message, "preferred_contact_method": "phone",
                   "assigned_to": request.user.pk}
    form = ManualEnquiryForm(request.POST or None, initial=initial)
    if request.method == "POST" and form.is_valid():
        e = form.save(commit=False)
        e.source = Enquiry.Source.MANUAL
        e.consent_given, e.consent_at = True, timezone.now()
        e.save()
        if cb and not cb.enquiry_id:
            cb.enquiry = e
            cb.save(update_fields=["enquiry", "updated_at"])
        log_action(AuditLog.Action.CREATED, request=request, obj=e)
        messages.success(request, f"Enquiry {e.reference} recorded.")
        return redirect("dashboard:enquiries_detail", public_id=e.public_id)
    return render_form(request, form, title="Record enquiry", cancel_url=reverse("dashboard:enquiries"),
                       intro="For enquiries received by phone, WhatsApp, email or in person.",
                       crumbs=[("Enquiries", reverse("dashboard:enquiries")), ("Record enquiry", None)],
                       fieldsets=[("Contact", ["full_name", "organisation", "email", "phone", "preferred_contact_method"]),
                                  ("Location", ["country", "county_state", "city", "project_location"]),
                                  ("Requirement", ["service", "project_type", "description", "estimated_budget", "budget_currency",
                                                   "preferred_start_date"]),
                                  ("Follow-up", ["assigned_to", "follow_up_date"])])


@dashboard_required(Perm.MANAGE_ENQUIRIES)
def enquiry_edit(request, public_id):
    e = get_object_or_404(Enquiry, public_id=public_id)
    form = ManualEnquiryForm(request.POST or None, instance=e)
    if request.method == "POST" and form.is_valid():
        form.save()
        log_action(AuditLog.Action.UPDATED, request=request, obj=e)
        messages.success(request, f"Enquiry {e.reference} saved.")
        return redirect("dashboard:enquiries_detail", public_id=e.public_id)
    return render_form(request, form, title=f"Edit enquiry {e.reference}",
                       cancel_url=reverse("dashboard:enquiries_detail", args=[e.public_id]),
                       crumbs=[("Enquiries", reverse("dashboard:enquiries")), (e.reference, reverse("dashboard:enquiries_detail", args=[e.public_id])), ("Edit", None)],
                       fieldsets=[("Contact", ["full_name", "organisation", "email", "phone", "preferred_contact_method"]),
                                  ("Location", ["country", "county_state", "city", "project_location"]),
                                  ("Requirement", ["service", "project_type", "description", "estimated_budget", "budget_currency",
                                                   "preferred_start_date"]),
                                  ("Follow-up", ["assigned_to", "follow_up_date"])],
                       extra={"obj": e})


@dashboard_required(Perm.VIEW_ENQUIRIES)
def enquiry_detail(request, public_id):
    e = get_object_or_404(Enquiry.objects.select_related("service", "assigned_to"), public_id=public_id)
    can_manage = has_perm(request.user, Perm.MANAGE_ENQUIRIES)
    wf_form = EnquiryWorkflowForm(instance=e, prefix="wf")
    note_form = EnquiryNoteForm(prefix="note")
    if request.method == "POST":
        if not can_manage:
            return redirect("dashboard:enquiries_detail", public_id=public_id)
        if "save_workflow" in request.POST:
            old = {"status": e.status, "assigned_to": e.assigned_to_id}
            wf_form = EnquiryWorkflowForm(request.POST, instance=e, prefix="wf")
            if wf_form.is_valid():
                e = wf_form.save()
                if old["status"] != e.status:
                    log_action(AuditLog.Action.STATUS_CHANGED, request=request, obj=e, details={"from": old["status"], "to": e.status})
                if e.assigned_to_id and e.assigned_to_id != old["assigned_to"] and e.assigned_to != request.user:
                    notify_users([e.assigned_to], category=Notification.Category.ENQUIRY,
                                 title=f"Enquiry assigned to you: {e.reference}", message=f"{e.full_name} — {e.service.name}",
                                 link=reverse("dashboard:enquiries_detail", args=[e.public_id]), email=True)
                messages.success(request, "Enquiry updated.")
                return redirect("dashboard:enquiries_detail", public_id=public_id)
        elif "add_note" in request.POST:
            note_form = EnquiryNoteForm(request.POST, prefix="note")
            if note_form.is_valid():
                n = note_form.save(commit=False)
                n.enquiry, n.author = e, request.user
                n.save()
                messages.success(request, "Note added.")
                return redirect("dashboard:enquiries_detail", public_id=public_id)
    client = Client.objects.filter(email__iexact=e.email, is_archived=False).first()
    return render(request, "dashboard/enquiries/detail.html", {
        "e": e, "wf_form": wf_form, "note_form": note_form, "notes": e.notes.select_related("author"),
        "can_manage": can_manage, "client": client, "projects": e.projects.filter(is_archived=False),
        "quotations": e.quotations.filter(is_archived=False),
        "crumbs": [("Enquiries", reverse("dashboard:enquiries")), (e.reference, None)],
    })


@require_POST
@dashboard_required(Perm.MANAGE_ENQUIRIES)
def enquiry_convert_client(request, public_id):
    e = get_object_or_404(Enquiry, public_id=public_id)
    try:
        client, created = client_from_enquiry(e, request.user, request)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("dashboard:enquiries_detail", public_id=public_id)
    messages.success(request, f"{'Created' if created else 'Linked to existing'} client {client.client_number}.")
    return redirect("dashboard:clients_detail", public_id=client.public_id)


@require_POST
@dashboard_required(Perm.MANAGE_ENQUIRIES)
def enquiry_convert_project(request, public_id):
    if not has_perm(request.user, Perm.MANAGE_PROJECTS, Perm.MANAGE_ENQUIRIES):
        return redirect("dashboard:enquiries_detail", public_id=public_id)
    e = get_object_or_404(Enquiry, public_id=public_id)
    try:
        client, _ = client_from_enquiry(e, request.user, request)
        project = project_from_enquiry(e, client, request.user, request)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("dashboard:enquiries_detail", public_id=public_id)
    messages.success(request, f"Project {project.reference} created and the enquiry marked as won.")
    return redirect("dashboard:projects_detail", public_id=project.public_id)


@dashboard_required(Perm.VIEW_ENQUIRIES)
def enquiry_attachment(request, public_id):
    e = get_object_or_404(Enquiry, public_id=public_id)
    return serve_private_file(request, e.attachment, e.attachment_original_name, obj=e)


@require_POST
@dashboard_required(Perm.MANAGE_ENQUIRIES)
def enquiry_archive(request, public_id):
    e = get_object_or_404(Enquiry, public_id=public_id)
    e.is_archived, e.archived_at, e.status = True, timezone.now(), Enquiry.Status.ARCHIVED
    e.save(update_fields=["is_archived", "archived_at", "status", "updated_at"])
    log_action(AuditLog.Action.ARCHIVED, request=request, obj=e)
    messages.success(request, f"Enquiry {e.reference} archived.")
    return redirect("dashboard:enquiries")


# ===================================================================== clients
CLIENT_FILTERS = [
    Filter("country", "Country", "country__code", lambda: CountryConfiguration.objects.values_list("code", "name"), "All countries"),
    Filter("category", "Category", "category", Client.Category.choices, "All categories"),
]


def _client_qs():
    return Client.objects.filter(is_archived=False).select_related("country").annotate(
        n_projects=Count("projects", filter=Q(projects__is_archived=False), distinct=True),
        n_invoices=Count("invoices", filter=Q(invoices__is_archived=False), distinct=True),
    )


@dashboard_required(Perm.VIEW_CLIENTS)
def client_list(request):
    qs, page, ctx = build_list(request, _client_qs(), search_fields=["client_number", "name", "organisation", "email", "phone", "city"],
                               filters=CLIENT_FILTERS, order=["name"])
    ctx.update({
        "page_title": "Clients", "page_intro": "Every client's details and full history in one place.",
        "export_url": reverse("dashboard:clients_export"),
        "create_url": reverse("dashboard:clients_create") if has_perm(request.user, Perm.MANAGE_CLIENTS) else "",
        "create_label": "Add client", "search_placeholder": "Client ID, name, email, phone",
        "empty_icon": "people", "empty_title": "No clients yet",
        "empty_text": "Add clients directly, or convert an enquiry into a client.", "crumbs": [("Clients", None)],
    })
    return render(request, "dashboard/clients/list.html", ctx)


@dashboard_required(Perm.VIEW_CLIENTS)
def client_export(request):
    qs, _, _ = build_list(request, _client_qs(), search_fields=["client_number", "name", "organisation", "email"],
                          filters=CLIENT_FILTERS, per_page=100000, order=["name"])
    rows = [(c.client_number, c.name, c.organisation, c.email, c.phone, c.country.name, c.county_state, c.city,
             c.physical_address, c.get_category_display(), c.registration_details, c.created_at.date(), c.n_projects,
             c.n_invoices) for c in qs]
    return csv_response("clients", ["Client ID", "Name", "Organisation", "Email", "Phone", "Country", "County/State", "City",
                                    "Address", "Category", "Registration", "Registered", "Projects", "Invoices"], rows)


@dashboard_required(Perm.MANAGE_CLIENTS)
def client_form(request, public_id=None):
    client = get_object_or_404(Client, public_id=public_id, is_archived=False) if public_id else None
    form = ClientForm(request.POST or None, instance=client)
    if request.method == "POST" and form.is_valid():
        c = form.save(commit=False)
        if not client:
            c.created_by = request.user
        c.save()
        log_action(AuditLog.Action.UPDATED if client else AuditLog.Action.CREATED, request=request, obj=c)
        messages.success(request, f"Client {c.client_number} saved.")
        return redirect("dashboard:clients_detail", public_id=c.public_id)
    title = f"Edit {client.name}" if client else "Add client"
    return render_form(request, form, title=title, crumbs=[("Clients", reverse("dashboard:clients")), (title, None)],
                       cancel_url=reverse("dashboard:clients_detail", args=[client.public_id]) if client else reverse("dashboard:clients"),
                       fieldsets=[("Client", ["name", "organisation", "category", "email", "phone"]),
                                  ("Location", ["country", "county_state", "city", "physical_address"]),
                                  ("Other", ["kra_pin", "registration_details", "notes"])])


@dashboard_required(Perm.VIEW_CLIENTS)
def client_detail(request, public_id):
    c = get_object_or_404(Client.objects.select_related("country", "portal_user"), public_id=public_id)
    perms = request.user
    ctx = {
        "c": c, "crumbs": [("Clients", reverse("dashboard:clients")), (c.client_number, None)],
        "enquiries": Enquiry.objects.filter(Q(email__iexact=c.email) | Q(pk=c.source_enquiry_id), is_archived=False).select_related("service").distinct()[:20],
        "projects": c.projects.filter(is_archived=False)[:20] if has_perm(perms, Perm.VIEW_PROJECTS) else None,
        "quotations": c.quotations.filter(is_archived=False).select_related("currency")[:20] if has_perm(perms, Perm.VIEW_QUOTATIONS) else None,
        "invoices": c.invoices.filter(is_archived=False).select_related("currency")[:20] if has_perm(perms, Perm.VIEW_FINANCIALS, Perm.MANAGE_INVOICES) else None,
        "tickets": c.support_tickets.all()[:10],
    }
    return render(request, "dashboard/clients/detail.html", ctx)


@require_POST
@dashboard_required(Perm.MANAGE_CLIENTS)
def client_invite(request, public_id):
    c = get_object_or_404(Client, public_id=public_id, is_archived=False)
    try:
        invite_to_portal(c, request.user, request)
        messages.success(request, f"Portal invitation sent to {c.email}.")
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return redirect("dashboard:clients_detail", public_id=public_id)


@require_POST
@dashboard_required(Perm.MANAGE_CLIENTS)
def client_portal_link(request, public_id):
    """A set-password link the office sends by WhatsApp or SMS: for clients who can't get email,
    or before the site's email service is switched on. Shown once; valid for 2 hours."""
    from django.conf import settings as dj_settings
    from django.utils.cache import add_never_cache_headers

    c = get_object_or_404(Client, public_id=public_id, is_archived=False)
    try:
        user = invite_to_portal(c, request.user, request, send_email=False)
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
        return redirect("dashboard:clients_detail", public_id=public_id)
    link = request.build_absolute_uri(user.portal_link)
    digits = "".join(ch for ch in c.phone if ch.isdigit())
    if digits.startswith("0"):   # local number: add the country code (Kenya 254, Nigeria 234)
        digits = {"NG": "234"}.get(getattr(c.country, "code", ""), "254") + digits[1:]
    text = (f"Hello {c.name.split(' ')[0]}, here is your Kelhonic client portal link to set your password "
            f"(valid for 2 hours): {link}")
    from urllib.parse import quote
    response = render(request, "dashboard/clients/portal_link.html", {
        "c": c, "link": link, "hours": dj_settings.PASSWORD_RESET_TIMEOUT // 3600,
        "wa_url": f"https://wa.me/{digits}?text={quote(text)}" if digits else "",
        "sms_url": f"sms:{c.phone}?body={quote(text)}",
        "crumbs": [("Clients", reverse("dashboard:clients")), (c.name, reverse("dashboard:clients_detail", args=[c.public_id])), ("Sign-in link", None)],
    })
    add_never_cache_headers(response)
    return response


@require_POST
@dashboard_required(Perm.MANAGE_CLIENTS)
def client_archive(request, public_id):
    c = get_object_or_404(Client, public_id=public_id, is_archived=False)
    c.is_archived, c.archived_at = True, timezone.now()
    c.save(update_fields=["is_archived", "archived_at", "updated_at"])
    if c.portal_user:
        c.portal_user.is_active = False
        c.portal_user.save(update_fields=["is_active"])
    log_action(AuditLog.Action.ARCHIVED, request=request, obj=c)
    messages.success(request, f"Client {c.client_number} archived. Their records are kept.")
    return redirect("dashboard:clients")
