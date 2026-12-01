"""Client rules: de-duplication, enquiry conversion, portal invitations."""
from django.contrib.auth import get_user_model
from django.contrib.auth.tokens import default_token_generator
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils.encoding import force_bytes
from django.utils.http import urlsafe_base64_encode

from apps.audit.models import AuditLog
from apps.audit.services import log_action
from apps.core.models import CountryConfiguration
from apps.core.utils import send_templated_email

from .models import Client

User = get_user_model()


def find_duplicate(email, exclude_pk=None):
    qs = Client.objects.filter(email__iexact=(email or "").strip(), is_archived=False)
    if exclude_pk:
        qs = qs.exclude(pk=exclude_pk)
    return qs.first()


@transaction.atomic
def client_from_enquiry(enquiry, user, request=None):
    """Return (client, created). Re-uses an existing active client with the same email."""
    existing = find_duplicate(enquiry.email)
    if existing:
        return existing, False
    country = CountryConfiguration.objects.filter(code=enquiry.country).first()
    if country is None:
        raise ValidationError("This enquiry is from outside Kenya and Nigeria. Create the client manually and choose the country.")
    client = Client.objects.create(
        name=enquiry.full_name, organisation=enquiry.organisation, email=enquiry.email, phone=enquiry.phone,
        country=country, county_state=enquiry.county_state, city=enquiry.city,
        category=Client.Category.BUSINESS if enquiry.organisation else Client.Category.INDIVIDUAL,
        source_enquiry=enquiry, created_by=user,
    )
    log_action(AuditLog.Action.CREATED, request=request, user=user, obj=client, details={"from_enquiry": enquiry.reference})
    return client, True


def _set_password_link(user):
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = default_token_generator.make_token(user)
    return reverse("portal:password_reset_confirm", kwargs={"uidb64": uid, "token": token})


@transaction.atomic
def invite_to_portal(client, staff_user, request=None, send_email=True):
    """Create (or re-send) a client portal login and email a set-password link.
    With send_email=False nothing is emailed; the caller shows the link to staff to send by WhatsApp/SMS."""
    if client.portal_user_id:
        user = client.portal_user
    else:
        if User.objects.filter(email__iexact=client.email).exclude(user_type=User.UserType.CLIENT).exists():
            raise ValidationError("A staff account already uses this email address.")
        user = User.objects.filter(email__iexact=client.email, user_type=User.UserType.CLIENT).first()
        if user is None:
            user = User(username=f"client-{client.client_number.lower()}", email=client.email,
                        first_name=client.name.split(" ")[0][:150], user_type=User.UserType.CLIENT)
            user.set_unusable_password()
            user.save()
        client.portal_user = user
        client.save(update_fields=["portal_user", "updated_at"])
    link = _set_password_link(user)
    if send_email:
        send_templated_email(
            "Your Kelhonic client portal account", "emails/portal_invite.html",
            {"client": client, "link": link}, client.email,
        )
    log_action(AuditLog.Action.USER_CREATED, request=request, user=staff_user, obj=user,
               details={"portal_for": client.client_number, "via": "email" if send_email else "shared link"})
    user.portal_link = link
    return user
