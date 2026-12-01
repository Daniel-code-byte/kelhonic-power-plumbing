"""
"Forgot password?" for staff (dashboard) and clients (portal).

* Each sign-in page only resets its own kind of account: the staff page never emails a client,
  and the client page never emails a staff member (so nobody gets a link to the wrong area).
* The reply is always the same "check your email" page, so nobody can find out which addresses
  have accounts.
* When the live site has no email service yet, the page says so and explains what to do instead,
  rather than pretending a link was sent.
"""
from django.conf import settings
from django.contrib.auth.forms import PasswordResetForm

from .models import CustomUser


def email_ready():
    """True when reset emails can actually leave the site."""
    if getattr(settings, "EMAIL_ENABLED", False):
        return True
    backend = getattr(settings, "EMAIL_BACKEND", "")
    return "locmem" in backend or settings.DEBUG   # tests, and local development (printed to the console)


class StaffPasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        for user in super().get_users(email):
            if user.user_type == CustomUser.UserType.STAFF or user.is_superuser:
                yield user


class ClientPasswordResetForm(PasswordResetForm):
    def get_users(self, email):
        # Clients invited by the office may not have chosen a password yet (their invite link expired):
        # the same link lets them set one.
        users = CustomUser.objects.filter(email__iexact=email, is_active=True, is_superuser=False,
                                          user_type=CustomUser.UserType.CLIENT)
        return (u for u in users if u.email.casefold() == email.casefold())
