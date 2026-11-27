"""Google review requests, online quote signing, technician offline mode, alerts, off-site backups, CI."""
import base64
import io
import os
import shutil
import struct
import tempfile
import zlib
from datetime import timedelta
from decimal import Decimal
from pathlib import Path
from unittest import skipUnless

from django.conf import settings
from django.core import mail
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.network import services
from apps.network.models import FieldJob, GoogleReviewClick, JobUpdate

from .test_network import Base


def tiny_png():
    """A valid 1x1 PNG, built by hand."""
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    raw = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)) + \
        chunk(b"IDAT", zlib.compress(b"\x00\x10\x2b\x50")) + chunk(b"IEND", b"")
    return raw


class FieldJobMixin:
    def make_job(self, paid=True, status=None):
        from apps.finance.services import record_payment
        self.client.force_login(self.tech_user)
        self.client.post(reverse("netdash:field_job_new"), {
            "service_type": "electrical", "customer_name": "Grace Nashipai", "customer_phone": "0711222333",
            "customer_email": "grace@example.com", "town": self.maralal.pk, "location_detail": "Near Stabex",
            "description": "Sockets", "assessment": "Breaker",
            "lines-TOTAL_FORMS": "1", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "0", "lines-MAX_NUM_FORMS": "15",
            "lines-0-description": "Breaker", "lines-0-quantity": "1", "lines-0-unit": "pcs", "lines-0-unit_price": "2500"})
        job = FieldJob.objects.latest("created_at")
        inv = services.approve_job(job, self.ops)
        if paid:
            record_payment(invoice=inv, amount=inv.total, method="mpesa", user=self.finance, transaction_reference=f"T{job.pk}")
        FieldJob.objects.filter(pk=job.pk).update(created_at=timezone.now() - timedelta(days=1))   # logged yesterday
        job.refresh_from_db()
        return job


# ------------------------------------------------------------------------------------------- Google reviews
class GoogleReviewTests(FieldJobMixin, Base):
    def setUp(self):
        super().setUp()
        from apps.core.models import Office
        self.office = Office.objects.order_by("pk").first()
        self.office.google_review_url = "https://g.page/r/CTestReviewLink/review"
        self.office.save()

    def finished_job(self):
        job = self.make_job()
        services.start_work(job, self.tech_user)
        services.complete_job(job, self.tech_user, "Done")
        job.refresh_from_db()
        return job

    def test_only_google_links_accepted_for_offices(self):
        from apps.network.reviews import valid_google_review_url
        self.assertTrue(valid_google_review_url("https://g.page/r/abc/review"))
        self.assertTrue(valid_google_review_url("https://search.google.com/local/writereview?placeid=x"))
        for bad in ("http://g.page/r/abc", "https://evil.example/review", "javascript:alert(1)", "https://g.page.evil.com/"):
            self.assertFalse(valid_google_review_url(bad), bad)

    def test_link_offered_whatever_the_rating(self):
        job = self.finished_job()
        token = services.review_token(job)
        self.client.logout()
        r = self.client.post(reverse("network:review", args=[token]), {"rating": "1", "reviewer_name": "Grace", "comment": "Late"})
        self.assertContains(r, "Write a Google review")       # even after a 1-star review (no review gating)

    def test_click_is_counted_and_forwarded_to_google(self):
        job = self.finished_job()
        r = self.client.get(reverse("network:google_review", args=[services.review_token(job)]) + "?s=email")
        self.assertEqual(r.status_code, 302)
        self.assertEqual(r["Location"], self.office.google_review_url)
        self.assertEqual(GoogleReviewClick.objects.get().job, job)

    def test_not_offered_before_job_is_paid_and_done(self):
        job = self.make_job(paid=False)
        from apps.network.reviews import google_link
        self.assertIsNone(google_link(job))
        r = self.client.get(reverse("network:google_review", args=[services.review_token(job)]))
        self.assertEqual(r.status_code, 404)

    def test_review_email_includes_google_link(self):
        job = self.finished_job()
        mail.outbox.clear()
        services.send_review_request(job)
        self.assertTrue(any("Write a Google review" in (m.alternatives[0][0] if m.alternatives else m.body) for m in mail.outbox))

    def test_dashboard_shows_click_count(self):
        job = self.finished_job()
        GoogleReviewClick.objects.create(job=job, office=self.office, source="email")
        self.client.force_login(self.boss)
        r = self.client.get(reverse("netdash:performance"))
        self.assertContains(r, "opened the Google review link")


# ------------------------------------------------------------------------------------------- quote signing
class QuoteSigningTests(Base):
    def setUp(self):
        super().setUp()
        from apps.clients.models import Client
        from apps.quotations.models import Quotation, QuotationItem
        from apps.quotations.services import recalculate as recalc
        from apps.services.models import ServiceCategory
        today = timezone.localdate()
        self.c = Client.objects.create(name="Bursar", organisation="Lorroki Girls", email="bursar@example.com", phone="0722",
                                       country=self.ke)
        self.q = Quotation.objects.create(client=self.c, service_category=ServiceCategory.objects.first(), project_title="Rewire",
                                          project_location="Maralal", country=self.ke, currency=self.ke.currency, issue_date=today,
                                          expiry_date=today + timedelta(days=30), status=Quotation.Status.SENT)
        QuotationItem.objects.create(quotation=self.q, description="Cable", quantity=Decimal("10"), unit="m", unit_price=Decimal("100"))
        recalc(self.q)
        self.q.refresh_from_db()

    def sign_link(self):
        from apps.quotations import esign
        return reverse("quote_sign", args=[esign.token_for(self.q)])

    def test_sign_from_email_link_without_account(self):
        png = "data:image/png;base64," + base64.b64encode(tiny_png()).decode()
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(self.sign_link(), {"signer_name": "Jane Wanjiru", "signer_title": "Bursar",
                                                    "signer_email": "jane@example.com", "signature": png, "agree": "on"})
        self.assertEqual(r.status_code, 302)
        self.q.refresh_from_db()
        self.assertEqual(self.q.status, "accepted")
        sig = self.q.signatures.get()
        self.assertEqual((sig.signer_name, sig.method, sig.revision), ("Jane Wanjiru", "link", self.q.revision))
        self.assertTrue(bytes(sig.signature_png).startswith(b"\x89PNG"))
        signed_mail = [m for m in mail.outbox if "Signed quotation" in m.subject]
        self.assertEqual(len(signed_mail), 1)
        self.assertIn("jane@example.com", signed_mail[0].to)
        self.assertTrue(signed_mail[0].attachments[0][1].startswith(b"%PDF"))
        self.assertContains(self.client.get(self.sign_link()), "Signed by Jane Wanjiru")

    def test_signed_pdf_shows_electronic_signature(self):
        from apps.quotations import esign
        from apps.reports.pdf import quotation_pdf
        esign.sign(self.q, name="Jane Wanjiru", png=tiny_png(), agreed=True)
        self.q.refresh_from_db()
        pdf = quotation_pdf(self.q)
        self.assertTrue(pdf.startswith(b"%PDF"))

    def test_rules_name_terms_and_status(self):
        from apps.quotations import esign
        with self.assertRaises(ValidationError):
            esign.sign(self.q, name="Jane Wanjiru", agreed=False)
        with self.assertRaises(ValidationError):
            esign.sign(self.q, name="Jane", agreed=True)                 # first and last name needed
        esign.sign(self.q, name="Jane Wanjiru", agreed=True)
        self.q.refresh_from_db()
        with self.assertRaises(ValidationError):
            esign.sign(self.q, name="Someone Else", agreed=True)         # already accepted

    def test_expired_quotation_cannot_be_signed(self):
        from apps.quotations import esign
        self.q.expiry_date = self.q.issue_date = timezone.localdate() - timedelta(days=2)
        self.q.save()
        with self.assertRaises(ValidationError):
            esign.sign(self.q, name="Jane Wanjiru", agreed=True)

    def test_bad_signature_image_rejected(self):
        from apps.quotations import esign
        for bad in ("data:image/svg+xml;base64,PHN2Zz4=", "data:image/png;base64,bm90IGEgcG5n", "data:image/png;base64,@@@"):
            with self.assertRaises(ValidationError):
                esign.clean_signature_png(bad)
        self.assertIsNone(esign.clean_signature_png(""))

    def test_changes_after_signing_are_detected(self):
        from apps.quotations import esign
        sig = esign.sign(self.q, name="Jane Wanjiru", agreed=True)
        self.assertTrue(esign.is_intact(sig))
        item = self.q.items.first()
        item.unit_price = Decimal("150")
        item.save()
        sig.refresh_from_db()
        self.assertFalse(esign.is_intact(sig))

    def test_tampered_or_foreign_link_is_404(self):
        self.assertEqual(self.client.get(self.sign_link()[:-3] + "xyz/").status_code, 404)

    def test_email_with_quote_has_sign_link(self):
        from apps.quotations.models import Quotation
        from apps.quotations.services import send_to_client
        self.q.status = Quotation.Status.APPROVED
        self.q.save()
        mail.outbox.clear()
        send_to_client(self.q, self.boss)
        body = mail.outbox[-1].alternatives[0][0] if mail.outbox[-1].alternatives else mail.outbox[-1].body
        self.assertIn("/quote/", body)

    def test_dashboard_shows_signature(self):
        from apps.quotations import esign
        esign.sign(self.q, name="Jane Wanjiru", title="Bursar", agreed=True)
        self.client.force_login(self.boss)
        r = self.client.get(reverse("dashboard:quotations_detail", args=[self.q.public_id]))
        self.assertContains(r, "Signed by Jane Wanjiru, Bursar")


# ------------------------------------------------------------------------------------------- offline mode
class OfflineModeTests(FieldJobMixin, Base):
    def url(self, job):
        return reverse("netdash:field_job", args=[job.public_id])

    def test_saved_check_in_keeps_real_time_and_is_marked(self):
        job = self.make_job()
        when = timezone.now() - timedelta(hours=3)
        self.client.force_login(self.tech_user)
        r = self.client.post(self.url(job), {"action": "arrive", "lat": "1.0965", "lng": "36.6985", "acc": "12",
                                             "offline_id": "a1b2-c3", "client_time": when.isoformat()},
                             HTTP_X_KP_REPLAY="1")
        self.assertEqual(r.json()["ok"], True)
        job.refresh_from_db()
        self.assertTrue(job.arrival_offline)
        self.assertLess(abs((job.arrived_at - when).total_seconds()), 1)
        note = job.updates.filter(text__startswith="Technician arrived").get()
        self.assertTrue(note.recorded_offline)

    def test_same_saved_action_sent_twice_is_recorded_once(self):
        job = self.make_job()
        self.client.force_login(self.tech_user)
        data = {"action": "update", "kind": "progress", "text": "Cable laid", "visible_to_customer": "on",
                "offline_id": "dup-123", "client_time": (timezone.now() - timedelta(minutes=30)).isoformat()}
        services.start_work(job, self.tech_user)
        r1 = self.client.post(self.url(job), data, HTTP_X_KP_REPLAY="1")
        r2 = self.client.post(self.url(job), data, HTTP_X_KP_REPLAY="1")
        self.assertTrue(r1.json()["ok"] and r2.json()["ok"])
        self.assertEqual(job.updates.filter(text="Cable laid").count(), 1)
        self.assertTrue(job.updates.get(text="Cable laid").recorded_offline)

    def test_time_before_the_job_existed_is_ignored(self):
        job = self.make_job()
        self.client.force_login(self.tech_user)
        self.client.post(self.url(job), {"action": "arrive", "offline_id": "b1",
                                         "client_time": (job.created_at - timedelta(hours=1)).isoformat()}, HTTP_X_KP_REPLAY="1")
        job.refresh_from_db()
        self.assertFalse(job.arrival_offline)

    def test_future_or_very_old_times_are_ignored(self):
        job = self.make_job()
        self.client.force_login(self.tech_user)
        self.client.post(self.url(job), {"action": "arrive", "offline_id": "f1",
                                         "client_time": (timezone.now() + timedelta(days=1)).isoformat()}, HTTP_X_KP_REPLAY="1")
        job.refresh_from_db()
        self.assertFalse(job.arrival_offline)
        self.assertLess((timezone.now() - job.arrived_at).total_seconds(), 60)

    def test_saved_action_no_longer_valid_is_rejected_not_retried(self):
        job = self.make_job()
        self.client.force_login(self.tech_user)
        services.check_in(job, self.tech_user)
        r = self.client.post(self.url(job), {"action": "arrive", "offline_id": "late-1"}, HTTP_X_KP_REPLAY="1")
        self.assertEqual(r.status_code, 409)
        self.assertIn("already checked in", r.json()["error"])

    def test_only_technician_pages_may_be_saved_on_the_phone(self):
        job = self.make_job()
        self.client.force_login(self.tech_user)
        self.assertEqual(self.client.get(self.url(job))["X-KP-Offline-Cache"], "1")
        self.assertEqual(self.client.get(reverse("netdash:field"))["X-KP-Offline-Cache"], "1")
        self.client.force_login(self.boss)
        self.assertFalse(self.client.get(reverse("dashboard:overview")).has_header("X-KP-Offline-Cache"))

    def test_job_page_forms_and_scripts_are_ready_for_offline(self):
        job = self.make_job()
        self.client.force_login(self.tech_user)
        html = self.client.get(self.url(job)).content.decode()
        self.assertIn("data-offline-form", html)
        self.assertIn("kp-offline.js", html)
        self.assertIn("data-offline-bar", html)
        sw = self.client.get("/sw.js").content.decode()
        for marker in ("kp-field-v1", "sendOrQueue", "X-KP-Replay", "kp-logout", "indexedDB"):
            self.assertIn(marker, sw)

    def test_office_sees_sent_later_label(self):
        job = self.make_job()
        services.check_in(job, self.tech_user, at=timezone.now() - timedelta(hours=2))
        self.client.force_login(self.ops)
        self.assertContains(self.client.get(reverse("netdash:job", args=[job.public_id])), "No signal, sent later")


# ------------------------------------------------------------------------------------------- alerts
@override_settings(ALERT_EMAILS=["owner@example.com"], ERROR_ALERT_THRESHOLD=3)
class AlertTests(TestCase):
    def setUp(self):
        cache.clear()
        mail.outbox.clear()

    def test_new_error_alert_once(self):
        from apps.security.alerts import note_error
        note_error("fp1", True, "KeyError", "apps/x.py:1 in f", "/x/")
        note_error("fp1", False, "KeyError", "apps/x.py:1 in f", "/x/")
        subjects = [m.subject for m in mail.outbox]
        self.assertEqual(subjects, ["[Kelhonic alert] New error: KeyError"])

    def test_spike_alert(self):
        from apps.security.alerts import note_error
        for _ in range(5):
            note_error("fp2", False, "ValueError", "apps/y.py:2 in g", "/y/")
        self.assertEqual(len([m for m in mail.outbox if "server errors" in m.subject]), 1)   # throttled

    def test_unhandled_exception_triggers_alert(self):
        from apps.security.monitoring import capture_exception
        try:
            raise RuntimeError("boom")
        except RuntimeError:
            capture_exception(sender=None, request=None)
        self.assertTrue(any("New error: RuntimeError" in m.subject for m in mail.outbox))

    def test_monitor_reports_missing_backups_and_daily_tasks(self):
        out = io.StringIO()
        with self.assertRaises(SystemExit):
            call_command("monitor", stdout=out)
        text = out.getvalue()
        self.assertIn("No backup has ever run", text)
        self.assertIn("Daily tasks aren't running", text)
        self.assertTrue(any("No backup" in m.subject for m in mail.outbox))


# ------------------------------------------------------------------------------------------- off-site backups
class OffsiteEncryptionTests(SimpleTestCase):
    def test_round_trip_tamper_and_wrong_key(self):
        from apps.security import offsite
        key = offsite.load_key(offsite.generate_key())
        with tempfile.TemporaryDirectory() as d:
            src, enc, out = Path(d, "db.dump"), Path(d, "db.dump.enc"), Path(d, "restored")
            src.write_bytes(os.urandom(3 * offsite.CHUNK + 123))
            offsite.encrypt_file(src, enc, key)
            self.assertNotIn(src.read_bytes()[:64], enc.read_bytes())
            offsite.decrypt_file(enc, out, key)
            self.assertEqual(out.read_bytes(), src.read_bytes())
            with self.assertRaises(offsite.OffsiteError):
                offsite.decrypt_file(enc, Path(d, "x"), offsite.load_key(offsite.generate_key()))
            data = bytearray(enc.read_bytes())
            data[200] ^= 1
            enc.write_bytes(bytes(data))
            with self.assertRaises(offsite.OffsiteError):
                offsite.decrypt_file(enc, Path(d, "y"), key)
            self.assertFalse(Path(d, "y").exists())

    def test_bad_key_is_refused(self):
        from apps.security import offsite
        for bad in ("", "short", base64.urlsafe_b64encode(b"x" * 16).decode()):
            with self.assertRaises(offsite.OffsiteError):
                offsite.load_key(bad)


class OffsiteUploadTests(TestCase):
    def test_skipped_without_remote(self):
        from apps.security import backups, offsite
        with tempfile.TemporaryDirectory() as d, override_settings(BACKUP_DIR=d, OFFSITE_REMOTE=""):
            rec = backups.run(keep=2, include_files=False)
            offsite.upload(rec)
            self.assertEqual(rec.offsite_status, "skipped")

    @skipUnless(shutil.which("rclone"), "rclone not installed")
    def test_encrypted_upload_to_remote(self):
        from apps.security import backups, offsite
        with tempfile.TemporaryDirectory() as d:
            remote = os.path.join(d, "cloud")
            with override_settings(BACKUP_DIR=os.path.join(d, "local"), OFFSITE_REMOTE=remote,
                                   BACKUP_ENCRYPTION_KEY=offsite.generate_key()):
                rec = backups.run(keep=2, include_files=True)
                offsite.upload(rec)
                self.assertEqual(rec.offsite_status, "ok", rec.offsite_error)
                uploaded = sorted(p.name for p in Path(remote).rglob("*") if p.is_file())
                self.assertIn(rec.database_file + ".enc", uploaded)
                self.assertFalse(any(n == rec.database_file for n in uploaded))   # never the plain dump

    @skipUnless(shutil.which("rclone"), "rclone not installed")
    def test_failure_is_recorded(self):
        from apps.security import backups, offsite
        with tempfile.TemporaryDirectory() as d, override_settings(BACKUP_DIR=d, OFFSITE_REMOTE="missingremote:bucket",
                                                                    BACKUP_ENCRYPTION_KEY=offsite.generate_key()):
            rec = backups.run(keep=2, include_files=False)
            offsite.upload(rec)
            self.assertEqual(rec.offsite_status, "failed")
            self.assertTrue(rec.offsite_error)


# ------------------------------------------------------------------------------------------- CI and deploy
class DeployFilesTests(SimpleTestCase):
    def test_ci_workflow_runs_tests_on_postgres_and_security_audit(self):
        text = Path(settings.BASE_DIR, ".github", "workflows", "ci.yml").read_text()
        for needle in ("\n  tests:", "\n  security:", "image: postgres:16", "manage.py test tests",
                       "security_audit --deps", "check --deploy", "fetch-depth: 0", "compile_swahili --check"):
            self.assertIn(needle, text)

    def test_crontab_schedules_backup_daily_and_monitor(self):
        text = Path(settings.BASE_DIR, "deploy", "crontab.txt").read_text()
        for cmd in ("daily_tasks", "backup.sh", "monitor"):
            self.assertIn(cmd, text)


class ReferrerPolicyTests(SimpleTestCase):
    """`no-referrer` makes browsers send "Origin: null" on form posts, which Django's CSRF check refuses.
    Pages with POST forms must use `same-origin` (still hides token URLs from other websites)."""

    def test_no_page_with_forms_uses_no_referrer(self):
        import glob
        bad = []
        for path in glob.glob(os.path.join(settings.BASE_DIR, "templates", "**", "*.html"), recursive=True):
            text = open(path, encoding="utf-8").read()
            if 'content="no-referrer"' in text and ("<form" in text or "_sign_form" in text):
                bad.append(os.path.relpath(path, settings.BASE_DIR))
        self.assertEqual(bad, [])
