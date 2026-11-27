"""Projects, employees and client support tickets."""
import os
from datetime import timedelta

from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.permissions import Perm, dashboard_required, has_perm
from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.files import serve_private_file
from apps.core.models import CountryConfiguration
from apps.employees.models import Department, Employee
from apps.portal.models import SupportTicket, TicketMessage
from apps.projects import services as p_svc
from apps.projects.models import Project, ProjectImage, ProjectMilestone
from apps.reports.pdf import filename, project_report_pdf
from apps.services.models import ServiceCategory

from .forms_business import (AssignmentForm, EmployeeDocumentForm, EmployeeForm, MilestoneForm, ProjectDocumentForm,
                             ProjectForm, ProjectStatusForm, ProjectUpdateForm, TicketReplyForm)
from .forms_helpers import render_form
from .listing import Filter, build_list, csv_response
from .views_money import pdf_response

PROJECT_FILTERS = [
    Filter("status", "Status", "status", Project.Status.choices, "All statuses"),
    Filter("category", "Service", "category_id", lambda: ServiceCategory.objects.values_list("id", "short_title"), "All services"),
    Filter("country", "Country", "country__code", lambda: CountryConfiguration.objects.values_list("code", "name"), "All countries"),
]


def _visible_project(user, public_id):
    """Fetch a project the user is allowed to see, or 404 (no existence leak)."""
    return get_object_or_404(Project.objects.visible_to(user).select_related(
        "client", "category", "country", "project_manager", "currency", "quotation"), public_id=public_id)


def _can_update(user, project):
    if has_perm(user, Perm.MANAGE_PROJECTS):
        return True
    return has_perm(user, Perm.UPDATE_PROJECT_PROGRESS) and (
        project.project_manager_id == user.pk or project.assignments.filter(employee__user=user).exists())


# ===================================================================== projects
@dashboard_required(Perm.VIEW_PROJECTS, Perm.VIEW_ASSIGNED_PROJECTS)
def project_list(request):
    qs = Project.objects.visible_to(request.user).select_related("client", "category", "country", "project_manager")
    if request.GET.get("overdue") == "1":
        qs = qs.filter(expected_completion_date__lt=timezone.localdate()).exclude(status__in=["completed", "cancelled"])
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "title", "location", "client__name"],
                               filters=PROJECT_FILTERS, date_field="start_date")
    mine_only = not has_perm(request.user, Perm.VIEW_PROJECTS)
    ctx.update({
        "page_title": "My projects" if mine_only else "Projects",
        "page_intro": "Projects you manage or are assigned to." if mine_only else "Every project, its team, schedule and progress.",
        "export_url": "" if mine_only else reverse("dashboard:projects_export"),
        "create_url": reverse("dashboard:projects_create") if has_perm(request.user, Perm.MANAGE_PROJECTS) else "",
        "create_label": "New project", "search_placeholder": "Project ID, title, location or client", "empty_icon": "kanban",
        "empty_title": "No projects assigned to you yet" if mine_only else "No projects yet",
        "empty_text": "Projects appear here when you're added to a project team." if mine_only else "Create a project, or convert an accepted quotation or won enquiry.",
        "today": timezone.localdate(), "crumbs": [("Projects", None)],
    })
    return render(request, "dashboard/projects/list.html", ctx)


@dashboard_required(Perm.VIEW_PROJECTS)
def project_export(request):
    qs, _, _ = build_list(request, Project.objects.filter(is_archived=False).select_related("client", "category", "country", "currency", "project_manager"),
                          search_fields=["reference", "title"], filters=PROJECT_FILTERS, date_field="start_date", per_page=100000)
    rows = [(p.reference, p.title, p.client.name if p.client else "", p.category.short_title, p.country.name, p.location,
             p.project_manager.get_full_name() if p.project_manager else "", p.start_date or "", p.expected_completion_date or "",
             p.completion_date or "", p.currency.code if p.currency else "", p.budget or "", p.contract_value or "",
             p.get_status_display(), p.progress) for p in qs]
    return csv_response("projects", ["Project ID", "Title", "Client", "Service", "Country", "Location", "Manager", "Start",
                                     "Expected completion", "Actual completion", "Currency", "Budget", "Contract value",
                                     "Status", "Progress %"], rows)


@dashboard_required(Perm.MANAGE_PROJECTS)
def project_form(request, public_id=None):
    project = get_object_or_404(Project, public_id=public_id, is_archived=False) if public_id else None
    old_status = project.status if project else None
    initial = {}
    if not project and request.GET.get("client"):
        from apps.clients.models import Client
        c = Client.objects.filter(public_id=request.GET["client"]).first()
        if c:
            initial = {"client": c.pk, "country": c.country_id}
    form = ProjectForm(request.POST or None, request.FILES or None, instance=project, initial=initial)
    if request.method == "POST" and form.is_valid():
        p = form.save()
        if project and old_status != p.status:
            p.status = old_status  # route status changes through the service so they're logged and shared
            p_svc.change_status(p, form.cleaned_data["status"], request.user, request)
        log_action(AuditLog.Action.UPDATED if project else AuditLog.Action.CREATED, request=request, obj=p)
        messages.success(request, f"Project {p.reference} saved.")
        return redirect("dashboard:projects_detail", public_id=p.public_id)
    title = f"Edit {project.reference}" if project else "New project"
    return render_form(request, form, title=title, crumbs=[("Projects", reverse("dashboard:projects")), (title, None)],
                       cancel_url=reverse("dashboard:projects_detail", args=[project.public_id]) if project else reverse("dashboard:projects"),
                       fieldsets=[("Project", ["title", "client", "category", "country", "location", "description"]),
                                  ("Map position (optional)", ["latitude", "longitude"]),
                                  ("Schedule & team", ["project_manager", "status", "progress", "start_date",
                                                       "expected_completion_date", "completion_date"]),
                                  ("Financials (internal)", ["budget", "contract_value", "internal_notes"]),
                                  ("Public portfolio", ["is_public", "is_featured", "summary", "client_name",
                                                        "show_client_name", "cover_image"])])


@dashboard_required(Perm.VIEW_PROJECTS, Perm.VIEW_ASSIGNED_PROJECTS)
def project_detail(request, public_id):
    p = _visible_project(request.user, public_id)
    u = request.user
    can_manage = has_perm(u, Perm.MANAGE_PROJECTS)
    can_update = _can_update(u, p)
    show_money = has_perm(u, Perm.VIEW_FINANCIALS, Perm.MANAGE_PROJECTS)
    expenses = p.expenses.filter(is_archived=False).select_related("currency") if show_money else None
    exp_total = expenses.filter(approval_status="approved").aggregate(s=Sum("amount"))["s"] if show_money else None
    return render(request, "dashboard/projects/detail.html", {
        "p": p, "can_manage": can_manage, "can_update": can_update, "show_money": show_money,
        "team": p.assignments.select_related("employee__department"),
        "milestones": p.milestones.all(), "updates": p.updates.select_related("author")[:50],
        "photos": p.images.all(), "documents": p.documents.select_related("uploaded_by"),
        "expenses": expenses, "expense_total": exp_total, "invoices": p.invoices.filter(is_archived=False) if show_money else None,
        "assign_form": AssignmentForm(project=p) if can_manage else None,
        "milestone_form": MilestoneForm(prefix="ms") if can_manage else None,
        "update_form": ProjectUpdateForm(prefix="up") if can_update else None,
        "doc_form": ProjectDocumentForm(prefix="doc") if can_update else None,
        "status_form": ProjectStatusForm(initial={"status": p.status}) if can_manage else None,
        "today": timezone.localdate(),
        "crumbs": [("Projects", reverse("dashboard:projects")), (p.reference, None)],
    })


@require_POST
@dashboard_required(Perm.VIEW_PROJECTS, Perm.VIEW_ASSIGNED_PROJECTS)
def project_action(request, public_id, action):
    p = _visible_project(request.user, public_id)
    u = request.user
    back = redirect("dashboard:projects_detail", public_id=public_id)
    manage_actions = {"assign", "unassign", "milestone", "milestone_toggle", "status", "archive"}
    if action in manage_actions and not has_perm(u, Perm.MANAGE_PROJECTS):
        raise PermissionDenied
    if action not in manage_actions and not _can_update(u, p):
        raise PermissionDenied
    try:
        if action == "assign":
            f = AssignmentForm(request.POST, project=p)
            if f.is_valid():
                p_svc.assign_employee(p, f.cleaned_data["employee"], f.cleaned_data["role_on_project"], u, request)
                messages.success(request, f"{f.cleaned_data['employee'].full_name} added to the team.")
            else:
                messages.error(request, "Choose an employee to assign.")
        elif action == "unassign":
            a = get_object_or_404(p.assignments, pk=request.POST.get("assignment"))
            log_action(AuditLog.Action.UPDATED, request=request, obj=p, details={"unassigned": a.employee.employee_number})
            a.delete()
            messages.success(request, "Team member removed.")
        elif action == "milestone":
            f = MilestoneForm(request.POST, prefix="ms")
            if f.is_valid():
                m = f.save(commit=False)
                m.project, m.order = p, p.milestones.count()
                m.save()
                messages.success(request, "Milestone added.")
            else:
                messages.error(request, "Milestone needs a title.")
        elif action == "milestone_toggle":
            m = get_object_or_404(ProjectMilestone, pk=request.POST.get("milestone"), project=p)
            m.completed_at = None if m.completed_at else timezone.now()
            m.save(update_fields=["completed_at", "updated_at"])
            messages.success(request, f"Milestone {'completed' if m.completed_at else 're-opened'}.")
        elif action == "status":
            f = ProjectStatusForm(request.POST)
            if f.is_valid():
                p_svc.change_status(p, f.cleaned_data["status"], u, request, note=f.cleaned_data["note"])
                messages.success(request, f"Status set to {p.get_status_display()}.")
        elif action == "update":
            f = ProjectUpdateForm(request.POST, request.FILES, prefix="up")
            if f.is_valid():
                d = f.cleaned_data
                p_svc.add_update(p, u, kind=d["kind"], body=d["body"], progress=d["progress"],
                                 client_visible=d["client_visible"] and has_perm(u, Perm.MANAGE_PROJECTS), request=request)
                if d.get("photos"):
                    ProjectImage.objects.create(project=p, image=d["photos"], kind=d.get("photo_kind") or "progress",
                                                caption=d["body"][:200], uploaded_by=u, is_public=False)
                messages.success(request, "Update posted.")
            else:
                messages.error(request, "Update not posted: " + "; ".join(e for errs in f.errors.values() for e in errs))
        elif action == "document":
            f = ProjectDocumentForm(request.POST, request.FILES, prefix="doc")
            if f.is_valid():
                d = f.save(commit=False)
                d.project, d.uploaded_by, d.original_name = p, u, request.FILES["doc-file"].name[:255]
                d.save()
                messages.success(request, "Document uploaded.")
            else:
                messages.error(request, "Upload failed: " + "; ".join(e for errs in f.errors.values() for e in errs))
        elif action == "archive":
            p.is_archived, p.archived_at, p.is_public = True, timezone.now(), False
            p.save(update_fields=["is_archived", "archived_at", "is_public", "updated_at"])
            log_action(AuditLog.Action.ARCHIVED, request=request, obj=p)
            messages.success(request, f"Project {p.reference} archived.")
            return redirect("dashboard:projects")
    except ValidationError as exc:
        messages.error(request, exc.messages[0])
    return back


@dashboard_required(Perm.VIEW_PROJECTS, Perm.VIEW_ASSIGNED_PROJECTS)
def project_document(request, public_id, doc_id):
    p = _visible_project(request.user, public_id)
    d = get_object_or_404(p.documents, pk=doc_id)
    return serve_private_file(request, d.file, d.original_name or d.title, obj=p)


@dashboard_required(Perm.VIEW_PROJECTS, Perm.VIEW_ASSIGNED_PROJECTS)
def project_report(request, public_id):
    p = _visible_project(request.user, public_id)
    internal = has_perm(request.user, Perm.VIEW_FINANCIALS, Perm.MANAGE_PROJECTS)
    return pdf_response(project_report_pdf(p, include_internal=internal), filename("Project-report", p.reference),
                        inline=request.GET.get("view") == "1")


# ===================================================================== employees
EMPLOYEE_FILTERS = [
    Filter("department", "Department", "department_id", lambda: Department.objects.values_list("id", "name"), "All departments"),
    Filter("country", "Country", "country__code", lambda: CountryConfiguration.objects.values_list("code", "name"), "All countries"),
    Filter("status", "Status", "employment_status", Employee.Status.choices, "Any status"),
]


def _emp_qs():
    return Employee.objects.filter(is_archived=False).select_related("department", "country").annotate(
        n_projects=Count("assignments", filter=~Q(assignments__project__status__in=["completed", "cancelled"]), distinct=True))


@dashboard_required(Perm.MANAGE_EMPLOYEES, Perm.MANAGE_PROJECTS)
def employee_list(request):
    qs = _emp_qs()
    if request.GET.get("licences") == "1":
        qs = qs.filter(licence_expiry__lte=timezone.localdate() + timedelta(days=60))
    qs, page, ctx = build_list(request, qs, search_fields=["employee_number", "full_name", "position", "email", "phone"],
                               filters=EMPLOYEE_FILTERS, order=["full_name"])
    ctx.update({"page_title": "Employees", "page_intro": "Staff records, departments, licences and project assignments.",
                "export_url": reverse("dashboard:employees_export") if has_perm(request.user, Perm.MANAGE_EMPLOYEES) else "",
                "create_url": reverse("dashboard:employees_create") if has_perm(request.user, Perm.MANAGE_EMPLOYEES) else "",
                "create_label": "Add employee", "search_placeholder": "Number, name, position", "empty_icon": "person-badge",
                "empty_title": "No employees recorded", "empty_text": "Add your technical and office staff.",
                "today": timezone.localdate(), "show_sensitive": has_perm(request.user, Perm.MANAGE_EMPLOYEES),
                "crumbs": [("Employees", None)]})
    return render(request, "dashboard/employees/list.html", ctx)


@dashboard_required(Perm.MANAGE_EMPLOYEES)
def employee_export(request):
    qs, _, _ = build_list(request, _emp_qs(), search_fields=["employee_number", "full_name"], filters=EMPLOYEE_FILTERS,
                          per_page=100000, order=["full_name"])
    rows = [(e.employee_number, e.full_name, e.department.name, e.position, e.country.name, e.work_location, e.email,
             e.phone, e.employment_date, e.get_employment_type_display(), e.get_employment_status_display(),
             e.licence_expiry or "", e.n_projects) for e in qs]
    return csv_response("employees", ["Employee no.", "Name", "Department", "Position", "Country", "Location", "Email", "Phone",
                                      "Employed", "Type", "Status", "Licence expiry", "Active projects"], rows)


@dashboard_required(Perm.MANAGE_EMPLOYEES)
def employee_form(request, public_id=None):
    emp = get_object_or_404(Employee, public_id=public_id, is_archived=False) if public_id else None
    form = EmployeeForm(request.POST or None, request.FILES or None, instance=emp)
    if request.method == "POST" and form.is_valid():
        e = form.save()
        log_action(AuditLog.Action.UPDATED if emp else AuditLog.Action.CREATED, request=request, obj=e)
        messages.success(request, f"{e.full_name} ({e.employee_number}) saved.")
        return redirect("dashboard:employees_detail", public_id=e.public_id)
    title = f"Edit {emp.full_name}" if emp else "Add employee"
    return render_form(request, form, title=title, crumbs=[("Employees", reverse("dashboard:employees")), (title, None)],
                       cancel_url=reverse("dashboard:employees_detail", args=[emp.public_id]) if emp else reverse("dashboard:employees"),
                       fieldsets=[("Employee", ["full_name", "email", "phone", "photo", "user"]),
                                  ("Employment", ["department", "position", "country", "work_location", "employment_date",
                                                  "employment_type", "employment_status"]),
                                  ("Qualifications & licences", ["qualifications", "licences", "licence_expiry"]),
                                  ("Emergency contact (confidential)", ["emergency_contact_name", "emergency_contact_phone",
                                                                        "emergency_contact_relationship"]),
                                  ("Notes", ["notes"])])


@dashboard_required(Perm.MANAGE_EMPLOYEES, Perm.MANAGE_PROJECTS)
def employee_detail(request, public_id):
    e = get_object_or_404(Employee.objects.select_related("department", "country", "user"), public_id=public_id)
    sensitive = has_perm(request.user, Perm.MANAGE_EMPLOYEES)
    doc_form = EmployeeDocumentForm(request.POST or None, request.FILES or None) if sensitive else None
    if request.method == "POST" and sensitive and doc_form.is_valid():
        d = doc_form.save(commit=False)
        d.employee, d.uploaded_by, d.original_name = e, request.user, request.FILES["file"].name[:255]
        d.save()
        messages.success(request, "Document uploaded.")
        return redirect("dashboard:employees_detail", public_id=public_id)
    return render(request, "dashboard/employees/detail.html", {
        "e": e, "sensitive": sensitive, "doc_form": doc_form, "documents": e.documents.all() if sensitive else None,
        "assignments": e.assignments.select_related("project").order_by("-project__created_at"),
        "crumbs": [("Employees", reverse("dashboard:employees")), (e.full_name, None)],
    })


@dashboard_required(Perm.MANAGE_EMPLOYEES)
def employee_document(request, public_id, doc_id):
    e = get_object_or_404(Employee, public_id=public_id)
    d = get_object_or_404(e.documents, pk=doc_id)
    return serve_private_file(request, d.file, d.original_name or d.title, obj=e)


# ===================================================================== support tickets
TICKET_FILTERS = [Filter("status", "Status", "status", SupportTicket.Status.choices, "All statuses"),
                  Filter("category", "Category", "category", SupportTicket.Category.choices, "All categories")]


@dashboard_required(Perm.MANAGE_SUPPORT)
def ticket_list(request):
    qs = SupportTicket.objects.select_related("client", "assigned_to").annotate(n=Count("messages"))
    qs, page, ctx = build_list(request, qs, search_fields=["reference", "subject", "client__name"], filters=TICKET_FILTERS,
                               order=["-created_at"])
    ctx.update({"page_title": "Support requests", "page_intro": "Requests submitted by clients through the portal.",
                "search_placeholder": "Reference, subject or client", "empty_icon": "life-preserver",
                "empty_title": "No support requests", "empty_text": "Client requests from the portal appear here.",
                "crumbs": [("Support requests", None)]})
    return render(request, "dashboard/support/list.html", ctx)


@dashboard_required(Perm.MANAGE_SUPPORT)
def ticket_detail(request, public_id):
    t = get_object_or_404(SupportTicket.objects.select_related("client", "project"), public_id=public_id)
    form = TicketReplyForm(request.POST or None)
    if request.method == "POST":
        new_status = request.POST.get("status")
        if form.is_valid() and form.cleaned_data["body"].strip():
            TicketMessage.objects.create(ticket=t, author=request.user, from_staff=True, body=form.cleaned_data["body"])
            from apps.core.utils import send_templated_email
            send_templated_email(f"Reply to your request {t.reference}", "emails/ticket_reply.html",
                                 {"ticket": t, "body": form.cleaned_data["body"]}, t.client.email)
            if not new_status or new_status == t.status:
                new_status = SupportTicket.Status.AWAITING_CLIENT
        if new_status in SupportTicket.Status.values:
            t.status = new_status
        t.assigned_to = t.assigned_to or request.user
        t.save()
        messages.success(request, "Support request updated.")
        return redirect("dashboard:support_detail", public_id=public_id)
    return render(request, "dashboard/support/detail.html", {
        "t": t, "form": form, "thread": t.messages.select_related("author"), "statuses": SupportTicket.Status.choices,
        "crumbs": [("Support requests", reverse("dashboard:support")), (t.reference, None)],
    })


_unused = os
