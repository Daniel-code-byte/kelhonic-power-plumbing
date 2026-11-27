from django.db import transaction
from django.utils import timezone

from apps.accounts.models import Role
from apps.core.utils import get_client_ip, send_templated_email
from apps.notifications.models import Notification
from apps.notifications.services import notify_roles


def submit_application(form, vacancy, request):
    app = form.save(commit=False)
    app.vacancy = vacancy
    app.consent_given = True
    app.consent_at = timezone.now()
    app.cv_original_name = app.cv.name[:255]
    app.ip_address = get_client_ip(request) or None
    app.save()

    def _after():
        notify_roles(
            [Role.HR],
            category=Notification.Category.APPLICATION,
            title=f"New application: {vacancy.title}",
            message=f"{app.full_name} applied ({app.reference}).",
            link=f"/dashboard/careers/applications/{app.public_id}/",
        )
        send_templated_email(
            f"Application received — {vacancy.title}",
            "emails/application_confirmation.html",
            {"application": app, "vacancy": vacancy},
            app.email,
        )

    transaction.on_commit(_after)
    return app
