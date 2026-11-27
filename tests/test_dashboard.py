"""
Phase 3 tests: authentication, lockout, roles & permission enforcement,
user management, notifications isolation, audit logging, money
calculations, quotation workflow, invoices and payments.
"""
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.core.cache import cache
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.accounts.permissions import ROLE_PERMISSIONS, Perm, get_permissions, has_perm
from apps.audit.models import AuditLog
from apps.clients.models import Client
from apps.core.models import CountryConfiguration
from apps.core.money import calculate_totals, line_total
from apps.finance.models import PaymentMethod
from apps.finance.services import record_payment
from apps.invoices.models import Invoice, InvoiceItem
from apps.invoices.services import recalculate as recalc_invoice
from apps.invoices.services import refresh_payment_status
from apps.notifications.models import Notification
from apps.quotations.models import Quotation, QuotationItem
from apps.quotations.services import change_status
from apps.quotations.services import recalculate as recalc_quote
from apps.services.models import ServiceCategory

PASSWORD = "Str0ng-Test-Passw0rd!"


def make_user(username, role_code=None, **kw):
    role = Role.objects.get(code=role_code) if role_code else None
    u = CustomUser.objects.create_user(username, f"{username}@example.com", PASSWORD, role=role,
                                       first_name=username.title(), last_name="Test", **kw)
    return u


class DashboardBase(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.admin = make_user("boss", Role.SUPER_ADMIN)
        cls.sales = make_user("seller", Role.SALES)
        cls.finance = make_user("counter", Role.FINANCE)
        cls.md = make_user("director", Role.MANAGING_DIRECTOR)
        cls.electrician = make_user("sparky", Role.ELECTRICAL)
        cls.no_role = make_user("nobody")
        cls.client_user = make_user("customer", user_type=CustomUser.UserType.CLIENT)
        cls.ke = CountryConfiguration.objects.get(code="KE")
        cls.ng = CountryConfiguration.objects.get(code="NG")

    def setUp(self):
        cache.clear()

    def login(self, user):
        self.client.force_login(user)


# ------------------------------------------------------------------ authentication
class LoginTests(DashboardBase):
    url = reverse("dashboard:login")

    def test_login_with_username_and_email(self):
        r = self.client.post(self.url, {"username": "seller", "password": PASSWORD})
        self.assertRedirects(r, reverse("dashboard:overview"))
        self.client.logout()
        r = self.client.post(self.url, {"username": "SELLER@example.com", "password": PASSWORD})
        self.assertRedirects(r, reverse("dashboard:overview"))
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.LOGIN, user=self.sales).exists())

    def test_wrong_password_logged(self):
        r = self.client.post(self.url, {"username": "seller", "password": "nope"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED, username="seller").exists())

    @override_settings(LOGIN_MAX_ATTEMPTS=3)
    def test_lockout_blocks_even_correct_password(self):
        for _ in range(3):
            self.client.post(self.url, {"username": "seller", "password": "bad"})
        r = self.client.post(self.url, {"username": "seller", "password": PASSWORD})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Too many failed sign-in attempts")
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.LOCKOUT).exists())

    def test_client_and_roleless_accounts_refused(self):
        for u in ("customer", "nobody"):
            r = self.client.post(self.url, {"username": u, "password": PASSWORD})
            self.assertContains(r, "does not have access")
            self.assertNotIn("_auth_user_id", self.client.session)

    def test_inactive_user_refused(self):
        u = make_user("gone", Role.SALES, is_active=False)
        self.client.post(self.url, {"username": u.username, "password": PASSWORD})
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_open_redirect_blocked(self):
        r = self.client.post(self.url + "?next=https://evil.example/", {"username": "seller", "password": PASSWORD,
                                                                        "next": "https://evil.example/"})
        self.assertRedirects(r, reverse("dashboard:overview"))

    def test_next_within_dashboard_honoured(self):
        r = self.client.post(self.url, {"username": "boss", "password": PASSWORD, "next": "/dashboard/users/"})
        self.assertRedirects(r, "/dashboard/users/")

    def test_logout_requires_post(self):
        self.login(self.sales)
        self.assertEqual(self.client.get(reverse("dashboard:logout")).status_code, 405)
        r = self.client.post(reverse("dashboard:logout"))
        self.assertRedirects(r, reverse("dashboard:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_forced_password_change(self):
        u = make_user("newbie", Role.SALES, must_change_password=True)
        self.login(u)
        self.assertRedirects(self.client.get(reverse("dashboard:overview")), reverse("dashboard:password_change"))
        r = self.client.post(reverse("dashboard:password_change"), {
            "old_password": PASSWORD, "new_password1": "An0ther-Str0ng-Pass", "new_password2": "An0ther-Str0ng-Pass"})
        self.assertRedirects(r, reverse("dashboard:overview"))
        u.refresh_from_db()
        self.assertFalse(u.must_change_password)

    def test_password_reset_sends_email_without_enumeration(self):
        r1 = self.client.post(reverse("dashboard:password_reset"), {"email": "seller@example.com"})
        r2 = self.client.post(reverse("dashboard:password_reset"), {"email": "unknown@example.com"})
        self.assertRedirects(r1, reverse("dashboard:password_reset_done"))
        self.assertRedirects(r2, reverse("dashboard:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("/dashboard/password/reset/", mail.outbox[0].body)

    def test_password_hashed(self):
        self.assertNotEqual(self.sales.password, PASSWORD)
        self.assertTrue(self.sales.password.startswith(("argon2", "pbkdf2")))


# ------------------------------------------------------------------ permissions
class PermissionTests(DashboardBase):
    protected = {
        "dashboard:users": Perm.MANAGE_USERS,
        "dashboard:users_create": Perm.MANAGE_USERS,
        "dashboard:roles": Perm.VIEW_ROLES,
        "dashboard:audit_logs": Perm.VIEW_AUDIT_LOGS,
    }

    def test_anonymous_redirected_to_login(self):
        for name in ["dashboard:overview", "dashboard:notifications", *self.protected]:
            r = self.client.get(reverse(name))
            self.assertEqual(r.status_code, 302, name)
            self.assertTrue(r.url.startswith(reverse("dashboard:login")))

    def test_role_matrix_enforced_on_server(self):
        users = [self.admin, self.sales, self.finance, self.md, self.electrician]
        for user in users:
            self.login(user)
            for name, perm in self.protected.items():
                expected = 200 if has_perm(user, perm) else 403
                self.assertEqual(self.client.get(reverse(name)).status_code, expected, f"{user} {name}")

    def test_client_user_gets_403(self):
        self.login(self.client_user)
        self.assertEqual(self.client.get(reverse("dashboard:overview")).status_code, 403)

    def test_capabilities(self):
        self.assertEqual(get_permissions(self.admin), frozenset(Perm.LABELS))
        self.assertIn(Perm.APPROVE_QUOTATIONS, get_permissions(self.md))
        self.assertNotIn(Perm.APPROVE_QUOTATIONS, get_permissions(self.sales))
        self.assertNotIn(Perm.VIEW_FINANCIALS, get_permissions(self.sales))
        self.assertEqual(get_permissions(self.electrician), frozenset(ROLE_PERMISSIONS[Role.ELECTRICAL]))
        self.assertEqual(get_permissions(self.no_role), frozenset())
        self.assertEqual(get_permissions(self.client_user), frozenset())

    def test_sidebar_matches_permissions(self):
        self.login(self.sales)
        r = self.client.get(reverse("dashboard:overview"))
        self.assertNotContains(r, reverse("dashboard:users"))
        self.assertNotContains(r, reverse("dashboard:audit_logs"))
        self.login(self.admin)
        self.assertContains(self.client.get(reverse("dashboard:overview")), reverse("dashboard:users"))

    def test_overview_hides_financials_from_sales(self):
        self.login(self.sales)
        r = self.client.get(reverse("dashboard:overview"))
        self.assertNotContains(r, "Payments received")
        self.login(self.finance)
        self.assertContains(self.client.get(reverse("dashboard:overview")), "Payments received")


# ------------------------------------------------------------------ user management
class UserManagementTests(DashboardBase):
    def test_create_user_with_temp_password(self):
        self.login(self.admin)
        r = self.client.post(reverse("dashboard:users_create"), {
            "first_name": "Amina", "last_name": "Ali", "username": "amina", "email": "Amina@Example.com",
            "phone": "", "role": Role.objects.get(code=Role.HR).pk, "country": self.ke.pk,
            "password1": "Temp-Pass-2026!x", "password2": "Temp-Pass-2026!x",
        })
        self.assertRedirects(r, reverse("dashboard:users"))
        u = CustomUser.objects.get(username="amina")
        self.assertEqual(u.email, "amina@example.com")
        self.assertTrue(u.must_change_password)
        self.assertEqual(u.user_type, CustomUser.UserType.STAFF)
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.USER_CREATED, object_id=str(u.pk)).exists())

    def test_duplicate_email_rejected(self):
        self.login(self.admin)
        self.client.post(reverse("dashboard:users_create"), {
            "first_name": "X", "last_name": "Y", "username": "dupe", "email": "seller@example.com",
            "role": Role.objects.get(code=Role.HR).pk, "password1": "Temp-Pass-2026!x", "password2": "Temp-Pass-2026!x",
        })
        self.assertFalse(CustomUser.objects.filter(username="dupe").exists())

    def test_role_change_audited(self):
        self.login(self.admin)
        self.client.post(reverse("dashboard:users_edit", args=[self.sales.public_id]), {
            "first_name": "Seller", "last_name": "Test", "username": "seller", "email": "seller@example.com",
            "phone": "", "role": Role.objects.get(code=Role.FINANCE).pk, "country": "",
        })
        log = AuditLog.objects.get(action=AuditLog.Action.ROLE_CHANGED)
        self.assertEqual(log.details, {"from": "sales", "to": "finance"})

    def test_deactivate_ends_sessions_and_blocks_login(self):
        other = self.client_class()
        other.force_login(self.sales)
        self.login(self.admin)
        r = self.client.post(reverse("dashboard:users_toggle", args=[self.sales.public_id]))
        self.assertRedirects(r, reverse("dashboard:users"))
        self.sales.refresh_from_db()
        self.assertFalse(self.sales.is_active)
        self.assertEqual(other.get(reverse("dashboard:overview")).status_code, 302)  # signed out

    def test_cannot_deactivate_self(self):
        self.login(self.admin)
        self.client.post(reverse("dashboard:users_toggle", args=[self.admin.public_id]))
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_toggle_requires_post_and_permission(self):
        self.login(self.admin)
        self.assertEqual(self.client.get(reverse("dashboard:users_toggle", args=[self.sales.public_id])).status_code, 405)
        self.login(self.sales)
        self.assertEqual(self.client.post(reverse("dashboard:users_toggle", args=[self.finance.public_id])).status_code, 403)


# ------------------------------------------------------------------ notifications & audit
class NotificationTests(DashboardBase):
    def test_users_cannot_open_others_notifications(self):
        n = Notification.objects.create(recipient=self.admin, title="Private")
        self.login(self.sales)
        self.assertEqual(self.client.post(reverse("dashboard:notifications_open", args=[n.pk])).status_code, 404)

    def test_open_marks_read_and_skips_dead_links(self):
        n = Notification.objects.create(recipient=self.sales, title="T", link="/dashboard/enquiries/does-not-exist/")
        self.login(self.sales)
        r = self.client.post(reverse("dashboard:notifications_open", args=[n.pk]))
        self.assertRedirects(r, reverse("dashboard:notifications"))
        n.refresh_from_db()
        self.assertTrue(n.is_read)

    def test_mark_all(self):
        for i in range(3):
            Notification.objects.create(recipient=self.sales, title=f"N{i}")
        self.login(self.sales)
        self.client.post(reverse("dashboard:notifications_mark_all"))
        self.assertFalse(Notification.objects.filter(recipient=self.sales, is_read=False).exists())

    def test_audit_log_is_immutable(self):
        entry = AuditLog.objects.create(action=AuditLog.Action.CREATED, username="x")
        entry.details = {"tampered": True}
        with self.assertRaises(ValueError):
            entry.save()
        with self.assertRaises(ValueError):
            entry.delete()


# ------------------------------------------------------------------ money & business rules
class MoneyTests(TestCase):
    def test_line_total_rounding(self):
        self.assertEqual(line_total(Decimal("3"), Decimal("33.335")), Decimal("100.01"))

    def test_totals_with_discount_and_tax(self):
        t = calculate_totals([(Decimal("2"), Decimal("1500.00")), (Decimal("1"), Decimal("999.99"))],
                             Decimal("500.00"), Decimal("16"))
        self.assertEqual(t.subtotal, Decimal("3999.99"))
        self.assertEqual(t.taxable, Decimal("3499.99"))
        self.assertEqual(t.tax_amount, Decimal("560.00"))
        self.assertEqual(t.grand_total, Decimal("4059.99"))

    def test_discount_capped_and_validated(self):
        self.assertEqual(calculate_totals([(1, 100)], Decimal("250")).grand_total, Decimal("0.00"))
        with self.assertRaises(ValueError):
            calculate_totals([(1, 100)], tax_rate=Decimal("120"))

    def test_no_float_fields_for_money(self):
        from django.apps import apps
        from django.db.models import FloatField

        for model in apps.get_models():
            for field in model._meta.get_fields():
                self.assertNotIsInstance(field, FloatField, f"{model.__name__}.{field.name}")


class BusinessFlowTests(DashboardBase):
    def setUp(self):
        super().setUp()
        self.ke.default_tax_rate = Decimal("16.00")
        self.ke.save()
        self.client_rec = Client.objects.create(name="Acme", email="acme@example.com", phone="1", country=self.ke)
        self.cat = ServiceCategory.objects.create(line="electrical", name="Electrical", short_title="Electrical",
                                                  short_description="s", description="d")

    def make_quote(self, **kw):
        today = timezone.localdate()
        q = Quotation.objects.create(client=self.client_rec, service_category=self.cat, project_title="Wiring",
                                     project_location="Nairobi", country=self.ke, currency=self.ke.currency,
                                     issue_date=today, expiry_date=today + timedelta(days=30),
                                     tax_rate=self.ke.default_tax_rate, prepared_by=self.sales, **kw)
        QuotationItem.objects.create(quotation=q, description="Cable", quantity=Decimal("10"), unit="m", unit_price=Decimal("150"))
        recalc_quote(q)
        return q

    def test_duplicate_client_email_blocked(self):
        from django.db import IntegrityError, transaction

        with self.assertRaises(IntegrityError), transaction.atomic():
            Client.objects.create(name="Acme 2", email="ACME@example.com", phone="1", country=self.ke)

    def test_quotation_uses_country_tax(self):
        q = self.make_quote()
        self.assertEqual(q.tax_rate, Decimal("16.00"))
        self.assertEqual(q.grand_total, Decimal("1740.00"))
        self.assertEqual(q.currency.code, "KES")

    def test_currency_must_match_country(self):
        q = self.make_quote()
        q.currency = self.ng.currency
        with self.assertRaises(ValidationError):
            q.full_clean()

    def test_approval_workflow_and_permissions(self):
        q = self.make_quote()
        change_status(q, Quotation.Status.PENDING_APPROVAL, self.sales)
        with self.assertRaises(PermissionDenied):
            change_status(q, Quotation.Status.APPROVED, self.sales)
        change_status(q, Quotation.Status.APPROVED, self.md)
        self.assertEqual(q.approved_by, self.md)
        with self.assertRaises(ValidationError):
            change_status(q, Quotation.Status.ACCEPTED, self.sales)  # must be sent first
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.APPROVED, object_id=str(q.pk)).exists())

    def test_reopening_records_revision(self):
        q = self.make_quote()
        change_status(q, Quotation.Status.PENDING_APPROVAL, self.sales)
        change_status(q, Quotation.Status.APPROVED, self.md)
        change_status(q, Quotation.Status.DRAFT, self.sales, reason="Client changed scope")
        self.assertEqual(q.revision, 1)
        self.assertEqual(q.revisions.get().snapshot["grand_total"], "1740.00")
        self.assertIsNone(q.approved_by)

    def test_empty_quote_cannot_be_submitted(self):
        today = timezone.localdate()
        q = Quotation.objects.create(client=self.client_rec, service_category=self.cat, project_title="X",
                                     project_location="Y", country=self.ke, currency=self.ke.currency,
                                     issue_date=today, expiry_date=today)
        with self.assertRaises(ValidationError):
            change_status(q, Quotation.Status.PENDING_APPROVAL, self.sales)

    def make_invoice(self, due_in=30, status=Invoice.Status.ISSUED):
        today = timezone.localdate()
        inv = Invoice.objects.create(client=self.client_rec, country=self.ke, currency=self.ke.currency,
                                     issue_date=today - timedelta(days=40), due_date=today + timedelta(days=due_in),
                                     tax_rate=Decimal("16"), status=status)
        InvoiceItem.objects.create(invoice=inv, description="Works", quantity=Decimal("1"), unit_price=Decimal("10000"))
        recalc_invoice(inv)
        return inv

    def test_invoice_totals_and_partial_then_full_payment(self):
        inv = self.make_invoice()
        self.assertEqual(inv.total, Decimal("11600.00"))
        record_payment(invoice=inv, amount=Decimal("5000"), method=PaymentMethod.MPESA, user=self.finance,
                       transaction_reference="QWE123")
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PARTIALLY_PAID)
        self.assertEqual(inv.outstanding, Decimal("6600.00"))
        record_payment(invoice=inv, amount=Decimal("6600"), method=PaymentMethod.BANK_TRANSFER, user=self.finance)
        inv.refresh_from_db()
        self.assertEqual(inv.status, Invoice.Status.PAID)
        self.assertEqual(inv.outstanding, Decimal("0.00"))
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.PAYMENT_RECORDED).count() == 2)

    def test_overpayment_and_draft_payment_rejected(self):
        inv = self.make_invoice()
        with self.assertRaises(ValidationError):
            record_payment(invoice=inv, amount=Decimal("99999"), method=PaymentMethod.CASH, user=self.finance)
        draft = self.make_invoice(status=Invoice.Status.DRAFT)
        with self.assertRaises(ValidationError):
            record_payment(invoice=draft, amount=Decimal("10"), method=PaymentMethod.CASH, user=self.finance)

    def test_payment_takes_invoice_currency(self):
        inv = self.make_invoice()
        p = record_payment(invoice=inv, amount=Decimal("100"), method=PaymentMethod.CASH, user=self.finance)
        self.assertEqual(p.currency, inv.currency)

    def test_overdue_status(self):
        inv = self.make_invoice(due_in=-1)
        refresh_payment_status(inv)
        self.assertEqual(inv.status, Invoice.Status.OVERDUE)

    def test_overview_figures_come_from_records(self):
        inv = self.make_invoice()
        record_payment(invoice=inv, amount=Decimal("1600"), method=PaymentMethod.CASH, user=self.finance)
        self.login(self.finance)
        r = self.client.get(reverse("dashboard:overview"))
        money = {m["label"]: {row["code"]: row["amount"] for row in m["rows"]} for m in r.context["money"]}
        self.assertEqual(money["Total invoiced"]["KES"], Decimal("11600.00"))
        self.assertEqual(money["Payments received"]["KES"], Decimal("1600.00"))
        self.assertEqual(money["Outstanding balance"]["KES"], Decimal("10000.00"))
        self.assertEqual(money["Total invoiced"]["NGN"], Decimal("0"))  # never mixed/converted
