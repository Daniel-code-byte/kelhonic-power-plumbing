"""Call desk: public call-back requests, working hours, the staff queue, call logging and permissions."""
import json
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.callcenter import hours, services
from apps.callcenter.models import CallAttempt, CallbackRequest
from apps.core.models import WebsiteSetting
from apps.enquiries.models import Enquiry
from apps.notifications.models import Notification

PW = "Str0ng-Test-Passw0rd!"
NBO = ZoneInfo("Africa/Nairobi")


def at(y, m, d, hh, mm=0, tz=NBO):
    return datetime(y, m, d, hh, mm, tzinfo=tz)


class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        site = WebsiteSetting.load()
        site.notification_emails = "desk@example.com"
        site.callback_open_time, site.callback_close_time = time(8, 0), time(17, 0)
        site.callback_days, site.callback_target_minutes = "mon_sat", 60
        site.save()

        def user(name, role):
            return CustomUser.objects.create_user(name, f"{name}@example.com", PW, role=Role.objects.get(code=role),
                                                  first_name=name.title())
        cls.agent = user("agnes", Role.SALES)
        cls.agent2 = user("brian", Role.SALES)
        cls.manager = user("olivia", Role.OPERATIONS_MANAGER)
        cls.finance = user("felix", Role.FINANCE)
        cls.tech = user("sparky", Role.ELECTRICAL)

    def setUp(self):
        cache.clear()

    def make(self, **kw):
        data = dict(full_name="Mary Wambui", phone="0722 111 222", country="KE", topic="quote", source="website")
        data.update(kw)
        req, _ = services.create_request(**data)
        return req


class Hours(Base):
    # 23 Nov 2026 is a Monday
    def test_within_hours_due_after_target(self):
        due = hours.due_time("normal", "asap", now=at(2026, 11, 23, 10, 0))
        self.assertEqual(due, at(2026, 11, 23, 11, 0))

    def test_late_request_rolls_into_next_morning(self):
        due = hours.due_time("normal", "asap", now=at(2026, 11, 23, 16, 30))
        self.assertEqual(due, at(2026, 11, 24, 8, 30))  # 30 min today + 30 min tomorrow

    def test_sunday_skipped(self):
        due = hours.due_time("normal", "asap", now=at(2026, 11, 28, 20, 0))  # Saturday night
        self.assertEqual(due, at(2026, 11, 30, 9, 0))  # Monday 8:00 + 60 min

    def test_faults_are_faster(self):
        self.assertEqual(hours.due_time("high", "asap", now=at(2026, 11, 23, 10, 0)), at(2026, 11, 23, 10, 30))
        self.assertEqual(hours.due_time("urgent", "asap", now=at(2026, 11, 23, 10, 0)), at(2026, 11, 23, 10, 15))

    def test_preferred_window_in_customer_time(self):
        due = hours.due_time("normal", "afternoon", now=at(2026, 11, 23, 9, 0))
        self.assertEqual(due, at(2026, 11, 23, 13, 0))
        lagos = ZoneInfo("Africa/Lagos")
        due = hours.due_time("normal", "morning", now=at(2026, 11, 23, 15, 0), country="NG")
        self.assertEqual(due.astimezone(lagos).hour, 9)  # next Lagos morning, 8:00 + 60 min

    def test_open_or_closed(self):
        self.assertTrue(hours.is_open(at(2026, 11, 23, 9, 0)))
        self.assertFalse(hours.is_open(at(2026, 11, 23, 18, 0)))
        self.assertFalse(hours.is_open(at(2026, 11, 29, 10, 0)))  # Sunday

    def test_promise_text(self):
        req = self.make()
        self.assertIn("We'll call you by", hours.promise(req))
        self.assertIn("Tutakupigia kabla ya", hours.promise(req, "sw"))


class PublicForm(Base):
    def post(self, **kw):
        data = {"full_name": "Mary Wambui", "phone": "0722 111 222", "country": "KE", "location": "Kitengela",
                "topic": "repair", "preferred_time": "asap", "message": "Kitchen sockets dead", "email": "mary@example.com",
                "consent": "on"}
        data.update(kw)
        return self.client.post("/call-me/", data, follow=True)

    def test_page_in_both_languages_and_linked(self):
        self.assertContains(self.client.get("/call-me/"), "Request a call back")
        self.assertContains(self.client.get("/sw/call-me/"), "Omba tukupigie")
        for page in ("/", "/contact/"):
            self.assertContains(self.client.get(page), "/call-me/")

    def test_request_creates_alerts_and_confirms(self):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.post()
        req = CallbackRequest.objects.get()
        self.assertEqual((req.source, req.priority, req.status, req.location), ("website", "high", "new", "Kitengela"))
        self.assertContains(r, req.reference)
        self.assertContains(r, "call you by")
        self.assertTrue(Notification.objects.filter(recipient=self.agent, category="callback").exists())
        self.assertFalse(Notification.objects.filter(recipient=self.finance).exists())
        subjects = [m.subject for m in mail.outbox]
        self.assertTrue(any("Priority call-back" in s for s in subjects))       # team alert for faults
        self.assertTrue(any(req.reference in s for s in subjects))              # customer confirmation

    def test_validation(self):
        r = self.post(phone="123", consent="")
        self.assertContains(r, "valid phone number")
        self.assertFalse(CallbackRequest.objects.exists())

    def test_same_number_merges_into_open_request(self):
        self.post()
        self.post(phone="+254722111222", message="Also the geyser")
        self.assertEqual(CallbackRequest.objects.count(), 1)
        self.assertIn("geyser", CallbackRequest.objects.get().message)

    def test_rate_limited(self):
        with override_settings(FORM_RATE_LIMITS={"callback": (1, 3600)}):
            self.post()
            r = self.post(phone="0733 000 999")
            self.assertContains(r, "Too many requests")
        self.assertEqual(CallbackRequest.objects.count(), 1)

    def test_received_page_needs_a_fresh_request(self):
        self.assertRedirects(self.client.get("/call-me/received/"), "/call-me/")

    def test_privacy_and_robots(self):
        self.assertContains(self.client.get("/privacy/"), "Call-back requests")
        self.assertIn("Disallow: /call-me/received/", self.client.get("/robots.txt").content.decode())


class ChatAssistant(Base):
    def say(self, text, lang="en"):
        return self.client.post("/assistant/message/", json.dumps({"text": text, "lang": lang}),
                                content_type="application/json").json()

    def test_chat_books_a_call_back(self):
        for t in ("please call me back", "Grace Achieng", "0712 345 678", "/topic:repair", "/when:asap"):
            self.say(t)
        d = self.say("/yes")
        req = CallbackRequest.objects.get()
        self.assertIn(req.reference, d["messages"][0]["text"])
        self.assertEqual((req.source, req.topic, req.full_name), ("chat", "repair", "Grace Achieng"))

    def test_human_handoff_offers_call_back(self):
        self.assertIn("/callback", [c["send"] for c in self.say("talk to a person")["chips"]])


class Desk(Base):
    def test_queue_and_permissions(self):
        req = self.make(topic="complaint")
        self.client.force_login(self.agent)
        r = self.client.get("/dashboard/calls/")
        self.assertContains(r, "Mary Wambui")
        self.assertContains(r, f'href="tel:{req.tel}"')
        self.assertContains(self.client.get("/dashboard/"), "Call desk")
        for u in (self.finance, self.tech):
            self.client.force_login(u)
            self.assertIn(self.client.get("/dashboard/calls/").status_code, (302, 403))

    def test_take_log_and_complete(self):
        req = self.make()
        self.client.force_login(self.agent)
        url = f"/dashboard/calls/{req.public_id}/"
        self.client.post(url, {"action": "take"})
        req.refresh_from_db()
        self.assertEqual((req.assigned_to, req.status), (self.agent, "assigned"))
        self.client.post(url, {"action": "log", "log-result": "answered", "log-notes": "Wants a quote", "log-minutes": "5"})
        req.refresh_from_db()
        self.assertIsNotNone(req.first_contact_at)
        self.client.post(url, {"action": "complete", "done-outcome": "quote", "done-note": "Sending quote"})
        req.refresh_from_db()
        self.assertEqual((req.status, req.outcome), ("completed", "quote"))
        self.assertEqual(req.attempts.count(), 1)

    def test_three_unanswered_calls_mark_unreachable_and_email(self):
        req = self.make(email="mary@example.com")
        self.client.force_login(self.agent)
        url = f"/dashboard/calls/{req.public_id}/"
        with self.captureOnCommitCallbacks(execute=True):
            for i in range(3):
                self.client.post(url, {"action": "log", "log-result": "no_answer"})
                req.refresh_from_db()
                self.assertEqual(req.status, "scheduled" if i < 2 else "unreachable")
        self.assertTrue(any("tried to call" in m.subject for m in mail.outbox))

    def test_call_again_later(self):
        req = self.make()
        self.client.force_login(self.agent)
        when = (timezone.localtime() + timedelta(days=1)).replace(hour=10, minute=0, second=0, microsecond=0)
        self.client.post(f"/dashboard/calls/{req.public_id}/", {"action": "log", "log-result": "answered",
                                                                 "log-call_again_at": when.strftime("%Y-%m-%dT%H:%M")})
        req.refresh_from_db()
        self.assertEqual(req.status, "scheduled")
        self.assertEqual(timezone.localtime(req.due_at).hour, 10)

    def test_others_cannot_work_a_call_taken_by_someone(self):
        req = self.make()
        services.take(req, self.agent)
        self.client.force_login(self.agent2)
        r = self.client.post(f"/dashboard/calls/{req.public_id}/", {"action": "log", "log-result": "answered"})
        self.assertEqual(r.status_code, 403)
        self.assertFalse(CallAttempt.objects.exists())

    def test_manager_assigns_and_agent_is_notified(self):
        req = self.make()
        self.client.force_login(self.manager)
        self.client.post(f"/dashboard/calls/{req.public_id}/", {"action": "assign", "agent": self.agent2.pk})
        req.refresh_from_db()
        self.assertEqual(req.assigned_to, self.agent2)
        self.assertTrue(Notification.objects.filter(recipient=self.agent2, title__icontains="assigned").exists())
        # nobody outside the desk can be assigned
        self.client.post(f"/dashboard/calls/{req.public_id}/", {"action": "assign", "agent": self.finance.pk})
        req.refresh_from_db()
        self.assertEqual(req.assigned_to, self.agent2)

    def test_agents_cannot_assign(self):
        req = self.make()
        self.client.force_login(self.agent)
        self.client.post(f"/dashboard/calls/{req.public_id}/", {"action": "assign", "agent": self.agent2.pk})
        req.refresh_from_db()
        self.assertIsNone(req.assigned_to)

    def test_log_a_call_received(self):
        self.client.force_login(self.agent)
        r = self.client.post("/dashboard/calls/received/", {
            "full_name": "Peter Otieno", "phone": "0733 000 111", "country": "KE", "topic": "payment", "priority": "normal",
            "result_note": "Asked how to pay", "outcome": "payment"}, follow=True)
        req = CallbackRequest.objects.get()
        self.assertEqual((req.source, req.status, req.outcome, req.assigned_to), ("phone", "completed", "payment", self.agent))
        self.assertEqual(req.attempts.get().direction, "in")
        self.assertContains(r, req.reference)

    def test_inbound_needs_outcome_or_follow_up(self):
        self.client.force_login(self.agent)
        r = self.client.post("/dashboard/calls/received/", {"full_name": "Peter", "phone": "0733 000 111", "country": "KE",
                                                             "topic": "other", "priority": "normal", "result_note": "hi"})
        self.assertContains(r, "tick that the customer needs a call back")
        self.client.post("/dashboard/calls/received/", {"full_name": "Peter", "phone": "0733 000 111", "country": "KE",
                                                        "topic": "other", "priority": "normal", "result_note": "hi", "follow_up": "on"})
        self.assertEqual(CallbackRequest.objects.get().status, "scheduled")

    def test_quote_request_from_a_call(self):
        req = self.make(location="Maralal", message="Solar for a school")
        self.client.force_login(self.agent)
        r = self.client.get(f"/dashboard/enquiries/new/?callback={req.public_id}")
        self.assertContains(r, 'value="Mary Wambui"')
        self.assertContains(r, "Solar for a school")

    def test_overdue_reminders_once_per_hour(self):
        req = self.make()
        CallbackRequest.objects.filter(pk=req.pk).update(due_at=timezone.now() - timedelta(minutes=20))
        from unittest import mock
        with mock.patch("apps.callcenter.hours.is_open", return_value=True):
            self.assertEqual(services.send_overdue_reminders(), 1)
            self.assertEqual(services.send_overdue_reminders(), 0)
        self.assertTrue(Notification.objects.filter(title__startswith="Overdue call-back").exists())

    def test_report_and_overview(self):
        req = self.make()
        services.log_attempt(req, self.agent, result="answered")
        self.client.force_login(self.manager)
        r = self.client.get("/dashboard/reports/calls/")
        self.assertContains(r, req.reference)
        self.assertContains(r, "Median time to first call")
        self.assertContains(self.client.get("/dashboard/"), "Call-backs waiting")
        self.client.force_login(self.agent)  # agents don't get the management report
        self.assertIn(self.client.get("/dashboard/reports/calls/").status_code, (302, 403, 404))

    def test_settings_editable(self):
        boss = CustomUser.objects.create_user("boss", "boss@example.com", PW, role=Role.objects.get(code=Role.SUPER_ADMIN))
        self.client.force_login(boss)
        self.assertContains(self.client.get("/dashboard/content/site/calldesk/"), "callback_open_time")


class Danger(Base):
    def test_danger_words_make_it_urgent_and_flagged(self):
        req = self.make(topic="repair", message="Kitchen socket is sparking and smells of burning")
        self.assertEqual(req.priority, "urgent")
        self.client.force_login(self.agent)
        self.assertContains(self.client.get(f"/dashboard/calls/{req.public_id}/"), "Possible danger")

    def test_follow_up_with_danger_upgrades_open_request(self):
        req = self.make(topic="quote", message="Need a quote")
        self.assertEqual(req.priority, "normal")
        self.make(message="Now the meter box is smoking")
        req.refresh_from_db()
        self.assertEqual(req.priority, "urgent")


class FloatingCallButton(Base):
    def test_on_every_public_page_with_numbers_and_call_back_link(self):
        for path in ("/", "/about/", "/find/"):
            h = self.client.get(path).content.decode()
            self.assertIn("data-callfab", h, path)
            self.assertIn('href="/call-me/"', h, path)
            self.assertIn("js/kp-callfab.js", h, path)
        site = WebsiteSetting.load()
        site.primary_phone, site.whatsapp_number = "+254 768 294 026", "254768294036"
        site.save()
        h = self.client.get("/").content.decode()
        self.assertIn('href="tel:+254768294026"', h)
        self.assertIn("kp-callfab--l2", h)  # sits above chat + WhatsApp
        self.assertIn("Tupigie", self.client.get("/sw/").content.decode())
