"""
Daily alerts. Schedule with cron (e.g. 07:00 Nairobi):
    0 7 * * * cd /var/www/kelhonic/app && venv/bin/python manage.py send_scheduled_notifications

- Project deadlines within 3 days (project manager + team + operations)
- Overdue invoices: marks them overdue, alerts finance, emails the client a reminder (at most weekly)
- Enquiry follow-ups due today (assigned staff)
- Employee licences expiring within 30 days (HR)
"""
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.core.management.base import BaseCommand
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.utils import send_templated_email
from apps.employees.models import Employee
from apps.enquiries.models import Enquiry
from apps.invoices.models import Invoice
from apps.invoices.services import mark_overdue, pay_link
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles, notify_users
from apps.projects.models import Project


class Command(BaseCommand):
    help = "Send deadline, overdue, follow-up and licence-expiry notifications."

    def once(self, key, days=1):
        """Avoid repeating the same alert: returns True the first time within `days`."""
        return cache.add(f"sched:{key}", 1, days * 86400)

    def handle(self, *args, **opts):
        today = timezone.localdate()
        n = 0

        soon = Project.objects.filter(is_archived=False, expected_completion_date__range=(today, today + timedelta(days=3))) \
            .exclude(status__in=[Project.Status.COMPLETED, Project.Status.CANCELLED]).select_related("project_manager")
        for p in soon:
            if not self.once(f"deadline:{p.pk}:{p.expected_completion_date}", 1):
                continue
            people = {p.project_manager} | {a.employee.user for a in p.assignments.select_related("employee__user") if a.employee.user}
            notify_users([u for u in people if u], category=Notification.Category.PROJECT,
                         title=f"Deadline approaching: {p.reference} due {p.expected_completion_date:%d %b}",
                         message=p.title, link=f"/dashboard/projects/{p.public_id}/", email=True)
            notify_roles([Role.OPERATIONS_MANAGER], category=Notification.Category.PROJECT,
                         title=f"Deadline approaching: {p.reference}", link=f"/dashboard/projects/{p.public_id}/")
            n += 1

        mark_overdue(today)
        for inv in Invoice.objects.filter(status=Invoice.Status.OVERDUE, is_archived=False).select_related("client", "currency"):
            if not self.once(f"overdue:{inv.pk}", 7):
                continue
            notify_roles([Role.FINANCE], category=Notification.Category.INVOICE,
                         title=f"Invoice overdue: {inv.number} ({inv.currency.symbol} {inv.outstanding:,.2f})",
                         message=str(inv.client), link=f"/dashboard/invoices/{inv.public_id}/")
            send_templated_email(f"Payment reminder — invoice {inv.number}", "emails/invoice_reminder.html",
                                 {"invoice": inv, "pay_url": settings.SITE_URL.rstrip("/") + pay_link(inv)}, inv.client.email)
            n += 1

        for e in Enquiry.objects.filter(is_archived=False, follow_up_date=today).exclude(assigned_to=None) \
                .exclude(status__in=["won", "lost", "archived"]).select_related("assigned_to"):
            if self.once(f"followup:{e.pk}:{today}"):
                notify_users([e.assigned_to], category=Notification.Category.ENQUIRY, title=f"Follow up today: {e.reference}",
                             message=e.full_name, link=f"/dashboard/enquiries/{e.public_id}/")
                n += 1

        for emp in Employee.objects.filter(is_archived=False, licence_expiry__lte=today + timedelta(days=30)):
            if self.once(f"licence:{emp.pk}:{emp.licence_expiry}", 7):
                notify_roles([Role.HR], category=Notification.Category.SYSTEM,
                             title=f"Licence {'expired' if emp.licence_expiry < today else 'expiring'}: {emp.full_name}",
                             message=f"Expiry date {emp.licence_expiry:%d %b %Y}", link=f"/dashboard/employees/{emp.public_id}/")
                n += 1
        self.stdout.write(self.style.SUCCESS(f"{n} notification batch(es) sent."))
