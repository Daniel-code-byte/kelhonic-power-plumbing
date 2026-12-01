"""Forgot password: staff and client email links, manager-set temporary passwords, client WhatsApp links,
email via Brevo's API, the "email not switched on" notice, and owner recovery at deploy."""
import base64
import os
import re
from unittest import mock

from django.core import mail
from django.core.mail import EmailMultiAlternatives
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import CustomUser, Role
from apps.clients.models import Client
from apps.core.email_backends import BrevoEmailBackend
from apps.core.models import CountryConfiguration

PW = "Str0ng-Test-Passw0rd!"


def link_in(body):
    return re.search(r"https?://[^\s\"]+/(?:password/reset|password/set)/[^\s\"]+/", body).group(0)


@override_settings(STAFF_2FA_REQUIRED=False, OWNER_2FA_REQUIRED=False)
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        cls.ke = CountryConfiguration.objects.get(code="KE")
        cls.md = CustomUser.objects.create_user("md", "md@example.com", PW, first_name="Mary",
                                                role=Role.objects.get(code=Role.SUPER_ADMIN))   # manages users
        cls.sales = CustomUser.objects.create_user("sales", "sales@example.com", PW, first_name="Sam",
                                                   role=Role.objects.get(code="sales"))          # manages clients
        cls.staff = CustomUser.objects.create_user("peter", "peter@example.com", PW, first_name="Peter",
                                                   role=Role.objects.get(code="electrical"))
        cls.client_user = CustomUser.objects.create_user("client-1", "jane@example.com", PW, first_name="Jane",
                                                         user_type=CustomUser.UserType.CLIENT)

    def setUp(self):
        from django.core.cache import cache
        cache.clear()


class StaffReset(Base):
    def test_staff_link_resets_password_and_names_username(self):
        r = self.client.post(reverse("dashboard:password_reset"), {"email": "PETER@example.com"})
        self.assertRedirects(r, reverse("dashboard:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        msg = mail.outbox[0]
        self.assertIn("Your username: peter", msg.body)
        url = link_in(msg.body)
        r = self.client.get(url, follow=True)
        r = self.client.post(r.redirect_chain[-1][0], {"new_password1": "N3w-Strong-Passw0rd", "new_password2": "N3w-Strong-Passw0rd"})
        self.assertRedirects(r, reverse("dashboard:password_reset_complete"))
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.check_password("N3w-Strong-Passw0rd"))

    def test_staff_page_never_emails_a_client(self):
        self.client.post(reverse("dashboard:password_reset"), {"email": "jane@example.com"})
        self.assertEqual(len(mail.outbox), 0)

    @override_settings(EMAIL_ENABLED=False, EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend", DEBUG=False)
    def test_without_email_service_the_page_says_so(self):
        h = self.client.get(reverse("dashboard:password_reset")).content.decode()
        self.assertIn("Reset emails are not switched on yet", h)
        self.assertNotIn('name="email"', h)
        r = self.client.post(reverse("dashboard:password_reset"), {"email": "peter@example.com"})
        self.assertEqual(r.status_code, 200)   # no fake "check your email" page


class ClientReset(Base):
    def test_client_link_and_subject(self):
        self.client.post(reverse("portal:password_reset"), {"email": "jane@example.com"})
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("client portal", mail.outbox[0].subject)
        self.assertIn("/portal/password/set/", mail.outbox[0].body)

    def test_client_page_never_emails_staff(self):
        self.client.post(reverse("portal:password_reset"), {"email": "peter@example.com"})
        self.assertEqual(len(mail.outbox), 0)

    def test_invited_client_without_password_can_use_it(self):
        u = CustomUser.objects.create_user("client-2", "new@example.com", None, user_type=CustomUser.UserType.CLIENT)
        self.assertFalse(u.has_usable_password())
        self.client.post(reverse("portal:password_reset"), {"email": "new@example.com"})
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(EMAIL_ENABLED=False, EMAIL_BACKEND="django.core.mail.backends.console.EmailBackend", DEBUG=False)
    def test_without_email_service_shows_office_contact(self):
        h = self.client.get(reverse("portal:password_reset")).content.decode()
        self.assertIn("Contact our office", h)


class ManagerHelp(Base):
    def test_temporary_password(self):
        self.client.force_login(self.md)
        r = self.client.post(reverse("dashboard:users_temp_password", args=[self.staff.public_id]))
        self.assertEqual(r.status_code, 200)
        password = re.search(r'<code class="fs-5">(Kp-[^<]+)</code>', r.content.decode()).group(1)
        self.assertIn("no-store", r["Cache-Control"])
        self.staff.refresh_from_db()
        self.assertTrue(self.staff.check_password(password))
        self.assertTrue(self.staff.must_change_password)
        other = self.client_class()
        other.post(reverse("dashboard:login"), {"username": "peter", "password": password})
        self.assertRedirects(other.get(reverse("dashboard:overview")), reverse("dashboard:password_change"))

    def test_manager_cannot_touch_owner_or_self(self):
        owner = CustomUser.objects.create_superuser("own", "own@example.com", PW)
        self.client.force_login(self.md)
        self.assertEqual(self.client.post(reverse("dashboard:users_temp_password", args=[owner.public_id])).status_code, 403)
        r = self.client.post(reverse("dashboard:users_temp_password", args=[self.md.public_id]))
        self.assertRedirects(r, reverse("dashboard:users_edit", args=[self.md.public_id]))
        self.md.refresh_from_db()
        self.assertTrue(self.md.check_password(PW))

    def test_staff_without_permission_refused(self):
        self.client.force_login(self.staff)
        r = self.client.post(reverse("dashboard:users_temp_password", args=[self.md.public_id]))
        self.assertIn(r.status_code, (302, 403))
        self.md.refresh_from_db()
        self.assertTrue(self.md.check_password(PW))

    def test_send_reset_link(self):
        self.client.force_login(self.md)
        self.client.post(reverse("dashboard:users_send_reset", args=[self.staff.public_id]))
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["peter@example.com"])

    def test_client_whatsapp_link(self):
        c = Client.objects.create(name="Jane Wanjiku", email="jane.w@example.com", phone="0712 345 678", country=self.ke)
        self.client.force_login(self.sales)
        r = self.client.post(reverse("dashboard:clients_portal_link", args=[c.public_id]))
        h = r.content.decode()
        self.assertEqual(r.status_code, 200)
        self.assertIn("https://wa.me/254712345678?text=", h)
        self.assertEqual(len(mail.outbox), 0)
        c.refresh_from_db()
        self.assertIsNotNone(c.portal_user)
        url = re.search(r'value="(http[^"]+)"', h).group(1)
        r = self.client_class().get(url, follow=True)
        self.assertContains(r, "new_password1")


class BrevoBackend(TestCase):
    def test_sends_html_text_and_attachment(self):
        msg = EmailMultiAlternatives("Invoice", "Plain body", "Kelhonic <info@getkelhonic.com>", ["a@example.com"],
                                     cc=["b@example.com"], reply_to=["office@getkelhonic.com"])
        msg.attach_alternative("<p>HTML body</p>", "text/html")
        msg.attach("inv.pdf", b"%PDF-1.4 x", "application/pdf")
        with mock.patch("apps.core.email_backends.requests.post") as post:
            post.return_value.status_code = 201
            sent = BrevoEmailBackend(api_key="k").send_messages([msg])
        self.assertEqual(sent, 1)
        args, kw = post.call_args
        self.assertEqual(args[0], "https://api.brevo.com/v3/smtp/email")
        self.assertEqual(kw["headers"]["api-key"], "k")
        body = kw["json"]
        self.assertEqual(body["sender"], {"email": "info@getkelhonic.com", "name": "Kelhonic"})
        self.assertEqual(body["htmlContent"], "<p>HTML body</p>")
        self.assertEqual(body["textContent"], "Plain body")
        self.assertEqual(body["cc"], [{"email": "b@example.com"}])
        self.assertEqual(base64.b64decode(body["attachment"][0]["content"]), b"%PDF-1.4 x")

    def test_plain_text_is_wrapped_and_errors_raise(self):
        msg = EmailMultiAlternatives("Hi", "a < b", "x@example.com", ["a@example.com"])
        with mock.patch("apps.core.email_backends.requests.post") as post:
            post.return_value.status_code = 400
            post.return_value.text = "bad sender"
            with self.assertRaises(RuntimeError):
                BrevoEmailBackend(api_key="k").send_messages([msg])
            self.assertIn("a &lt; b", post.call_args[1]["json"]["htmlContent"])
            self.assertEqual(BrevoEmailBackend(api_key="k", fail_silently=True).send_messages([msg]), 0)


class OwnerRecovery(TestCase):
    def test_reset_password_at_deploy(self):
        call_command("load_initial_content", verbosity=0)
        owner = CustomUser.objects.create_superuser("daniel", "d@example.com", PW)
        with mock.patch.dict(os.environ, {"NEW_PW": "Br4nd-New-Owner-Pass"}):
            call_command("create_owner", username="daniel", email="d@example.com", password_env="NEW_PW",
                         reset_password=True, stdout=open(os.devnull, "w"))
        owner.refresh_from_db()
        self.assertTrue(owner.check_password("Br4nd-New-Owner-Pass"))
        self.assertTrue(owner.is_superuser)

    def test_reset_never_creates_or_promotes(self):
        call_command("load_initial_content", verbosity=0)
        CustomUser.objects.create_user("daniel", "d@example.com", PW)   # not an owner
        with mock.patch.dict(os.environ, {"NEW_PW": "Br4nd-New-Owner-Pass"}):
            call_command("create_owner", username="daniel", email="d@example.com", password_env="NEW_PW",
                         reset_password=True, stdout=open(os.devnull, "w"))
        u = CustomUser.objects.get(username="daniel")
        self.assertFalse(u.is_superuser)
        self.assertTrue(u.check_password(PW))
