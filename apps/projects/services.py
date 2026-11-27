"""Project rules: creation from enquiries/quotations, assignments, progress and status."""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.utils import send_templated_email
from apps.notifications.models import Notification
from apps.notifications.services import notify_users

from .models import Project, ProjectAssignment, ProjectUpdate


@transaction.atomic
def project_from_enquiry(enquiry, client, user, request=None):
    from apps.enquiries.models import Enquiry

    project = Project.objects.create(
        title=f"{enquiry.service.name} — {enquiry.project_location}"[:200], category=enquiry.service,
        country=client.country, location=f"{enquiry.project_location}, {enquiry.city}"[:200],
        client=client, enquiry=enquiry, description=enquiry.description, status=Project.Status.PLANNING,
    )
    enquiry.status = Enquiry.Status.WON
    enquiry.save(update_fields=["status", "updated_at"])
    log_action(AuditLog.Action.CREATED, request=request, user=user, obj=project, details={"from_enquiry": enquiry.reference})
    return project


@transaction.atomic
def project_from_quotation(quotation, user, request=None):
    from apps.quotations.models import Quotation

    if quotation.status != Quotation.Status.ACCEPTED:
        raise ValidationError("Only accepted quotations can be converted into projects.")
    if quotation.projects.filter(is_archived=False).exists():
        raise ValidationError("A project already exists for this quotation.")
    project = Project.objects.create(
        title=quotation.project_title, category=quotation.service_category, country=quotation.country,
        location=quotation.project_location, client=quotation.client, enquiry=quotation.enquiry, quotation=quotation,
        description=quotation.service_description or quotation.project_title, currency=quotation.currency,
        contract_value=quotation.grand_total, status=Project.Status.PLANNING,
    )
    log_action(AuditLog.Action.CREATED, request=request, user=user, obj=project, details={"from_quotation": quotation.number})
    return project


def assign_employee(project, employee, role_on_project, user, request=None):
    assignment, created = ProjectAssignment.objects.get_or_create(
        project=project, employee=employee, defaults={"role_on_project": role_on_project, "assigned_by": user}
    )
    if not created:
        raise ValidationError(f"{employee.full_name} is already on this project.")
    log_action(AuditLog.Action.UPDATED, request=request, user=user, obj=project,
               details={"assigned": employee.employee_number, "role": role_on_project})
    if employee.user_id:
        notify_users([employee.user], category=Notification.Category.PROJECT,
                     title=f"New project assigned: {project.reference}", message=project.title,
                     link=f"/dashboard/projects/{project.public_id}/", email=True)
    return assignment


@transaction.atomic
def add_update(project, user, *, kind, body, progress=None, client_visible=False, request=None):
    update = ProjectUpdate.objects.create(project=project, author=user, kind=kind, body=body,
                                          progress=progress, client_visible=client_visible)
    if progress is not None:
        project.progress = progress
        project.save(update_fields=["progress", "updated_at"])
    if client_visible:
        transaction.on_commit(lambda: notify_client_of_update(project, update))
    return update


@transaction.atomic
def change_status(project, new_status, user, request=None, note=""):
    if new_status not in Project.Status.values:
        raise ValidationError("Unknown project status.")
    old = project.status
    if old == new_status:
        return project
    project.status = new_status
    fields = ["status", "updated_at"]
    if new_status == Project.Status.COMPLETED:
        project.progress = 100
        project.completion_date = project.completion_date or timezone.localdate()
        fields += ["progress", "completion_date"]
    project.save(update_fields=fields)
    upd = ProjectUpdate.objects.create(
        project=project, author=user, kind=ProjectUpdate.Kind.STATUS, client_visible=True,
        body=f"Status changed from {Project.Status(old).label} to {Project.Status(new_status).label}." + (f"\n{note}" if note else ""),
    )
    log_action(AuditLog.Action.STATUS_CHANGED, request=request, user=user, obj=project, details={"from": old, "to": new_status})
    transaction.on_commit(lambda: notify_client_of_update(project, upd))
    return project


def notify_client_of_update(project, update):
    client = project.client
    if not client or not client.email:
        return
    send_templated_email(f"Project update — {project.reference}", "emails/project_update.html",
                         {"project": project, "update": update, "client": client}, client.email)
