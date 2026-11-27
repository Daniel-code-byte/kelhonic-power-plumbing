"""Two-step sign-in, idle timeout, fraud scan, backups, health and status pages."""
import time
from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.audit.models import AuditLog
from apps.network import services
from apps.network.models import PaymentReport
from apps.security import fraud, totp
from apps.security.models import BackupRecord, ErrorEvent, FraudFlag, JobRun, StaffTOTP

from .test_network import PW, Base, user


class TOTPMath(Base):
    def test_rfc6238_vector(self):
        # RFC 6238 SHA-1 test secret "12345678901234567890" at T=59 → 94287082 (8 digits); 6 digits → 287082
        import base64
        secret = base64.b32encode(b"12345678901234567890").decode()
        self.assertEqual(totp._code(secret, 59 // 30), "287082")
        self.assertEqual(totp.match(secret, "287082", t=59), 1)
        self.assertIsNone(totp.match(secret, "287082", last_step=1, t=59))  # no replay

    def test_secret_encrypted_at_rest(self):
        s = totp.new_secret()
        enc = totp.encrypt(s)
        self.assertNotIn(s, enc)
        self.assertEqual(totp.decrypt(enc), s)


class TwoStep(Base):
    def code_for(self, device, offset=0):
        secret = totp.decrypt(device.secret_encrypted)
        return totp._code(secret, totp.now_step() + offset)

    def test_setup_then_login_needs_code(self):
        self.client.force_login(self.ops)
        self.client.post(reverse("security:two_step"), {"action": "start"})
        device = StaffTOTP.objects.get(user=self.ops)
        page = self.client.get(reverse("security:two_step")).content.decode()
        self.assertIn("<svg", page)
        r = self.client.post(reverse("security:two_step"), {"action": "confirm", "code": "000000"})
        self.assertContains(r, "didn&#x27;t match")
        r = self.client.post(reverse("security:two_step"), {"action": "confirm", "code": self.code_for(device)})
        self.assertContains(r, "recovery codes")
        device.refresh_from_db()
        self.assertTrue(device.is_active)
        self.assertEqual(len(device.recovery_hashes), 8)
        recovery = r.context["codes"][0]
        self.client.logout()
        # password alone isn't enough
        r = self.client.post(reverse("dashboard:login"), {"username": "opsman", "password": PW})
        self.assertRedirects(r, reverse("security:verify"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("dashboard:overview")).status_code, 302)
        self.client.post(reverse("security:verify"), {"code": "123456"})
        self.assertNotIn("_auth_user_id", self.client.session)
        r = self.client.post(reverse("security:verify"), {"code": recovery})
        self.assertEqual(r.status_code, 302)
        self.assertEqual(int(self.client.session["_auth_user_id"]), self.ops.pk)
        device.refresh_from_db()
        self.assertEqual(len(device.recovery_hashes), 7)  # used once
        self.assertTrue(AuditLog.objects.filter(action=AuditLog.Action.LOGIN_FAILED, details__reason="wrong 2-step code").exists())

    def test_pending_step_expires(self):
        self.client.force_login(self.ops)
        self.client.post(reverse("security:two_step"), {"action": "start"})
        d = StaffTOTP.objects.get(user=self.ops)
        self.client.post(reverse("security:two_step"), {"action": "confirm", "code": self.code_for(d)})
        self.client.logout()
        self.client.post(reverse("dashboard:login"), {"username": "opsman", "password": PW})
        s = self.client.session
        s["kp_2fa_pending"]["at"] -= 600
        s.save()
        self.assertRedirects(self.client.get(reverse("security:verify")), reverse("dashboard:login"), fetch_redirect_response=False)

    @override_settings(STAFF_2FA_REQUIRED=True)
    def test_required_mode_sends_to_setup(self):
        self.client.force_login(self.ops)
        self.assertRedirects(self.client.get(reverse("dashboard:overview")), reverse("security:two_step"), fetch_redirect_response=False)
        self.assertEqual(self.client.get(reverse("security:two_step")).status_code, 200)


class IdleTimeout(Base):
    def test_staff_signed_out_after_idle(self):
        self.client.force_login(self.ops)
        self.assertEqual(self.client.get(reverse("dashboard:overview")).status_code, 200)
        s = self.client.session
        s["kp_last_seen"] = int(time.time()) - 31 * 60
        s.save()
        r = self.client.get(reverse("dashboard:overview"))
        self.assertEqual(r.status_code, 302)
        self.assertIn("/dashboard/login/", r["Location"])
        self.assertNotIn("_auth_user_id", self.client.session)


class Fraud(Base):
    def test_rules_raise_once_and_badge(self):
        services.dispatch_job(professional=self.pro, user=self.ops, customer_name="Me", customer_phone=self.pro.call_phone,
                              town=self.maralal, location_detail="x", description="y", service_type="electrical")
        PaymentReport.objects.create(professional=self.pro, reporter_name="A", reporter_phone="0700000001", details="asked for cash")
        for i in range(11):
            AuditLog.objects.create(action=AuditLog.Action.LOGIN_FAILED, username=f"u{i % 5}", ip_address="203.0.113.9")
        new = fraud.scan(notify=False)
        rules = {f.rule for f in new}
        self.assertTrue({"self_dealing", "direct_payment", "failed_logins"} <= rules, rules)
        self.assertEqual(fraud.scan(notify=False), [])  # no duplicates
        self.client.force_login(self.boss)
        h = self.client.get(reverse("security:alerts")).content.decode()
        self.assertIn("customer phone is the technician", h)
        flag = FraudFlag.objects.get(rule="self_dealing")
        self.client.post(reverse("security:alert_update", args=[flag.pk]), {"status": "dismissed", "note": "Family job, approved"})
        flag.refresh_from_db()
        self.assertEqual((flag.status, flag.handled_by), ("dismissed", self.boss))
        self.client.force_login(self.ops)
        self.assertEqual(self.client.get(reverse("security:alerts")).status_code, 403)


class Reliability(Base):
    def test_healthz(self):
        r = self.client.get("/healthz/")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["database"], "ok")
        self.assertNotIn("version", r.json())

    def test_backup_and_rotation(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d, override_settings(BACKUP_DIR=d):
            from apps.security import backups
            rec = backups.run(keep=2, include_files=False)
            self.assertEqual(rec.status, "ok", rec.error)
            self.assertTrue(backups.verify(rec))
            for _ in range(2):
                time.sleep(1.05)
                backups.run(keep=2, include_files=False)
            import os
            self.assertEqual(len([f for f in os.listdir(d) if f.endswith((".json.gz", ".dump"))]), 2)

    def test_error_capture_and_status_page(self):
        from django.core.signals import got_request_exception
        try:
            raise ValueError("boom")
        except ValueError:
            got_request_exception.send(sender=None, request=mock.Mock(path="/x/", method="GET"))
            got_request_exception.send(sender=None, request=mock.Mock(path="/x/", method="GET"))
        e = ErrorEvent.objects.get()
        self.assertEqual((e.exception, e.count), ("ValueError", 2))
        self.client.force_login(self.boss)
        h = self.client.get(reverse("security:status")).content.decode()
        self.assertIn("ValueError", h)
        self.assertIn("No successful backup", h)

    def test_daily_tasks_records_run(self):
        from django.core.management import call_command
        with mock.patch("apps.finance.paystack.is_configured", return_value=False):
            call_command("daily_tasks", stdout=__import__("io").StringIO())
        run = JobRun.objects.get(name="daily_tasks")
        self.assertTrue(run.ok, run.output)
        self.assertIn("fraud scan: ok", run.output)
