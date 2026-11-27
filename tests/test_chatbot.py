"""Website chat assistant: answers, safety, tasks, privacy and the dashboard page."""
import json
import shutil
import tempfile
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.chatbot import engine, safety
from apps.chatbot.models import ChatLog
from apps.core.models import CountryConfiguration, WebsiteSetting
from apps.employees.models import Department, Employee
from apps.enquiries.models import Enquiry
from apps.network.models import Professional, ReceiptCheck, ServiceArea, Town
from apps.website.models import FAQ, ContactMessage

PW = "Str0ng-Test-Passw0rd!"
TMP = tempfile.mkdtemp()


@override_settings(MEDIA_ROOT=TMP, PRIVATE_MEDIA_ROOT=TMP)
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        site = WebsiteSetting.load()
        site.whatsapp_number = "254768294036"
        site.primary_phone = "+254 768 294 026"
        site.notification_emails = "team@example.com"
        site.save()
        ke = CountryConfiguration.objects.get(code="KE")
        tech = CustomUser.objects.create_user("sparky", "sparky@example.com", PW, role=Role.objects.get(code=Role.ELECTRICAL))
        emp = Employee.objects.create(full_name="Amos Lekuton", phone="0704000000", department=Department.objects.get(code="electrical"),
                                      position="Electrician", country=ke, work_location="Maralal",
                                      employment_date=timezone.localdate(), user=tech)
        cls.pro = Professional.objects.create(employee=emp, display_name="Amos Lekuton", profession="electrician",
                                              call_phone="+254704000000", whatsapp_phone="254704000000", is_approved=True,
                                              consent_given=True, pay_type="percent", pay_rate=Decimal("30"))
        ServiceArea.objects.create(professional=cls.pro, town=Town.objects.get(name="Maralal"), radius_km=40)

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        shutil.rmtree(TMP, ignore_errors=True)

    def setUp(self):
        cache.clear()

    def say(self, text, lang="en"):
        r = self.client.post("/assistant/message/", json.dumps({"text": text, "lang": lang, "page": "/"}),
                             content_type="application/json")
        self.assertIn(r.status_code, (200, 429))
        return r.json()

    @staticmethod
    def text(d):
        return "\n".join(m["text"] for m in d["messages"])

    @staticmethod
    def sends(d):
        return [c["send"] for c in d["chips"]]


class Widget(Base):
    def test_button_on_every_public_page_above_whatsapp(self):
        for path in ("/", "/about/", "/contact/", "/find/", "/sw/"):
            h = self.client.get(path).content.decode()
            self.assertIn('data-bot', h, path)
            self.assertIn("kp-bot--stacked", h, path)  # sits above the WhatsApp button
            self.assertIn("js/kp-assistant.js", h, path)
        self.assertIn("Msaidizi wa Kelhonic", self.client.get("/sw/").content.decode())

    def test_only_post_and_csrf_protected(self):
        self.assertEqual(self.client.get("/assistant/message/").status_code, 405)
        from django.test import Client
        strict = Client(enforce_csrf_checks=True)
        r = strict.post("/assistant/message/", json.dumps({"text": "hi"}), content_type="application/json")
        self.assertEqual(r.status_code, 403)

    def test_bad_json(self):
        r = self.client.post("/assistant/message/", "not json", content_type="application/json")
        self.assertEqual(r.status_code, 400)

    def test_robots_blocks_assistant(self):
        self.assertIn("Disallow: /assistant/", self.client.get("/robots.txt").content.decode())


class Answers(Base):
    def test_greeting_offers_main_tasks(self):
        d = self.say("")
        self.assertIn("assistant", self.text(d))
        for c in ("/find", "/quote", "/pay", "/verify", "/safety", "/contact", "/human"):
            self.assertIn(c, self.sends(d))

    def test_swahili(self):
        d = self.say("habari")
        self.assertEqual(d["lang"], "sw")
        self.assertIn("Habari", self.text(d))
        d = self.say("", lang="sw")
        self.assertIn("msaidizi", self.text(d))

    def test_follows_site_language_switch(self):
        self.say("hello", "en")
        self.assertEqual(self.say("/menu", "sw")["lang"], "sw")

    def test_common_questions(self):
        cases = {
            "what services do you offer": "Power & Energy",
            "where is your office in maralal": "Maralal",
            "how much does solar installation cost": "don't publish fixed prices",
            "pay invoice": "Pay an invoice",
            "do you work in Lagos": "Kenya and Nigeria",
            "are you a bot": "not a person",
            "jobs": "Careers",
            "client portal login": "Client portal",
            "Do you offer warranty?": "quotation",
            "the technician asked me to pay him directly": "never ask you to pay them directly",
            "how can I contact you": "+254 768 294 026",
        }
        for q, expected in cases.items():
            d = self.say(q)
            self.assertIn(expected, self.text(d) + json.dumps(d["messages"]), q)

    def test_human_handoff_links(self):
        d = self.say("I want to talk to a person")
        links = [l for m in d["messages"] for l in m["links"]]
        self.assertTrue(any(l["url"].startswith("https://wa.me/254768294036") for l in links))
        self.assertTrue(any(l["url"].startswith("tel:+254768294026") for l in links))

    def test_service_detail_and_links_follow_language(self):
        d = self.say("solar")
        self.assertIn("/quote:power-energy-solutions", self.sends(d))
        d = self.say("/svc:plumbing-installation-repairs", "sw")
        urls = [l["url"] for m in d["messages"] for l in m["links"]]
        self.assertTrue(any(u.startswith("/sw/services/") for u in urls), urls)

    def test_faq_answers(self):
        FAQ.objects.create(question="Do you install borehole pumps?", answer="Yes, we supply and install borehole pumps.",
                           category="Plumbing", is_published=True)
        d = self.say("can you install a borehole pump for me")
        self.assertIn("borehole pumps", self.text(d))

    def test_not_understood_is_honest(self):
        d = self.say("qwzx plmok")
        self.assertIn("not sure I understood", self.text(d))
        self.assertIn("/human", self.sends(d))
        self.assertFalse(ChatLog.objects.latest("id").answered)


class Safety(Base):
    def test_emergencies_come_first_with_numbers(self):
        for q, phrase in (("someone got electrocuted", "Do **not** touch them"), ("I smell gas", "cylinder valve"),
                          ("pipe burst in the kitchen", "main water valve"), ("my socket is sparking", "Stop using it"),
                          ("there is smoke from the meter box", "Never use water"),
                          ("a power line fell on the road", "10 metres")):
            d = self.say(q)
            t = self.text(d)
            self.assertIn("999", t, q)
            self.assertIn(phrase, t, q)

    def test_emergency_interrupts_a_task_then_resumes(self):
        self.say("/quote")
        self.say("/svc:electrical-installation-maintenance")
        d = self.say("wait my socket is sparking")
        self.assertIn("Stop using it", self.text(d))
        self.assertIn("/resume", self.sends(d))
        d = self.say("/resume")
        self.assertIn("full name", self.text(d))

    def test_practical_topics(self):
        self.assertIn("RCD", self.text(self.say("my breaker keeps tripping")))
        self.assertIn("carbon monoxide", self.text(self.say("is it ok to run a generator indoors with the fumes")))
        self.assertIn("extension", self.text(self.say("can I plug an extension into another extension")))
        d = self.say("/safety")
        self.assertTrue(any(s.startswith("/safety:") for s in self.sends(d)))

    def test_ordinary_words_do_not_raise_false_alarms(self):
        for q in ("bei ya kufunga sola ni ngapi", "I need a transformer installed", "wiring a new house"):
            t = self.text(self.say(q))
            self.assertNotIn("999", t, q)

    def test_every_topic_has_both_languages(self):
        for key, (emergency, ten, tsw, kws, en, sw) in safety.TOPICS.items():
            self.assertTrue(ten and tsw and kws and en and sw, key)


class Tasks(Base):
    def test_find_a_technician_by_town(self):
        self.pro.set_status("available")
        self.say("I need an electrician")
        d = self.say("Maralal")
        t = self.text(d)
        self.assertIn("Amos Lekuton", t)
        self.assertIn("Available now", t)
        self.assertIn("pay Kelhonic only", t)
        urls = [l["url"] for m in d["messages"] for l in m["links"]]
        self.assertIn(f"/find/{self.pro.slug}/", urls)
        self.assertTrue(any(u.startswith("/find/?") and "trade=electrician" in u for u in urls))

    def test_find_by_gps_and_unknown_place(self):
        self.say("/find:electrician")
        d = self.say("/gps:1.1000,36.7000")
        self.assertIn("Amos Lekuton", self.text(d))
        self.assertEqual(ChatLog.objects.latest("id").question, "[shared location]")
        self.say("/find:plumber")
        d = self.say("Atlantis")
        self.assertIn("couldn't find that place", self.text(d))

    def test_quote_request_creates_enquiry_and_alerts_team(self):
        self.say("I want a quote for plumbing")
        for step in ("Jane Wanjiru", "+254 712 345 678", "jane@example.com", "/country:KE", "Samburu", "Maralal",
                     "/type:residential"):
            self.say(step)
        d = self.say("Kitchen sink pipe leaking under the counter")
        self.assertIn("Please check your request", self.text(d))
        with self.captureOnCommitCallbacks(execute=True):
            d = self.say("/yes")
        e = Enquiry.objects.get()
        self.assertIn(e.reference, self.text(d))
        self.assertEqual((e.source, e.full_name, e.county_state, e.city, e.project_type), ("chat", "Jane Wanjiru", "Samburu", "Maralal", "residential"))
        self.assertEqual(e.service.line, "plumbing")
        self.assertTrue(e.consent_given)
        self.assertTrue(any(e.reference in m.subject for m in mail.outbox))
        # personal details are never kept in the chat log
        logged = " ".join(ChatLog.objects.values_list("question", flat=True))
        for secret in ("Jane", "712 345", "jane@example.com", "Kitchen sink"):
            self.assertNotIn(secret, logged)

    def test_quote_validates_and_can_be_declined(self):
        self.say("/quote:electrical-installation-maintenance")
        d = self.say("J")
        self.assertIn("full name", self.text(d))
        self.say("Peter Otieno")
        d = self.say("12")
        self.assertIn("doesn't look like a phone number", self.text(d))
        self.say("0712345678")
        d = self.say("not-an-email")
        self.assertIn("valid email", self.text(d))
        for step in ("peter@example.com", "/country:NG", "Lagos", "Ikeja", "/type:commercial", "Rewire the shop and add sockets"):
            self.say(step)
        d = self.say("/no")
        self.assertIn("haven't sent anything", self.text(d))
        self.assertFalse(Enquiry.objects.exists())

    def test_cancel_any_time(self):
        self.say("/quote")
        d = self.say("cancel")
        self.assertIn("stopped", self.text(d))
        d = self.say("hello")
        self.assertIn("Hello", self.text(d))  # back to normal questions

    def test_menu_command_leaves_a_half_finished_task(self):
        self.say("/quote")
        self.say("/contact")
        d = self.say("where are you located")
        self.assertIn("offices", self.text(d).lower())

    def test_receipt_check_is_logged_like_the_verify_page(self):
        self.say("check my receipt")
        self.say("PAY-NOPE-1")
        d = self.say("/skip")
        self.assertIn("could not find", self.text(d))
        self.assertTrue(ReceiptCheck.objects.filter(reference="PAY-NOPE-1", genuine=False).exists())

    def test_leave_a_message(self):
        self.say("I want to leave a message")
        for step in ("Tom Mboya", "tom@example.com", "/skip", "/country:KE", "Please call me about a generator"):
            self.say(step)
        with self.captureOnCommitCallbacks(execute=True):
            d = self.say("/yes")
        self.assertIn("reached our team", self.text(d))
        m = ContactMessage.objects.get()
        self.assertEqual((m.full_name, m.email, m.country), ("Tom Mboya", "tom@example.com", "KE"))


class Privacy(Base):
    def test_emails_and_numbers_masked(self):
        self.say("my email is someone@example.com and phone 0712 345 678, what services do you offer")
        q = ChatLog.objects.latest("id").question
        self.assertNotIn("someone@example.com", q)
        self.assertNotIn("0712 345 678", q)
        self.assertIn("[email]", q)

    def test_old_questions_deleted(self):
        old = ChatLog.objects.create(visitor="x", question="old", topic="unknown")
        ChatLog.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=120))
        self.say("hello")
        self.assertFalse(ChatLog.objects.filter(pk=old.pk).exists())

    def test_rate_limited(self):
        with override_settings(FORM_RATE_LIMITS={"chatbot": (3, 3600)}):
            for _ in range(3):
                self.say("hello")
            r = self.client.post("/assistant/message/", json.dumps({"text": "hello"}), content_type="application/json")
            self.assertEqual(r.status_code, 429)
            self.assertIn("/human", [c["send"] for c in r.json()["chips"]])

    def test_privacy_policy_mentions_assistant(self):
        self.assertIn("chat assistant", self.client.get("/privacy/").content.decode().lower())


class Dashboard(Base):
    def test_staff_see_questions_and_gaps(self):
        self.say("what services do you offer")
        self.say("qwzx plmok")
        boss = CustomUser.objects.create_user("boss", "boss@example.com", PW, role=Role.objects.get(code=Role.SUPER_ADMIN))
        self.client.force_login(boss)
        h = self.client.get("/dashboard/content/assistant/").content.decode()
        self.assertIn("Chat assistant", h)
        self.assertIn("qwzx plmok", h)
        self.assertIn("Questions it couldn't answer", h)
        h = self.client.get("/dashboard/content/assistant/", {"answered": "False"}).content.decode()
        self.assertNotIn("what services do you offer", h)
        self.assertIn("/dashboard/content/assistant/", self.client.get("/dashboard/content/").content.decode())

    def test_technicians_cannot_see_it(self):
        self.client.force_login(self.pro.employee.user)
        self.assertIn(self.client.get("/dashboard/content/assistant/").status_code, (302, 403))


class PreviewExport(Base):
    def test_export_has_answers_in_both_languages(self):
        data = engine.export_demo()
        for key in ("en/start", "sw/start", "en/contact", "sw/safety:shock", "en#pricing", "en/svc:plumbing-installation-repairs"):
            self.assertIn(key, data["answers"])
        self.assertIn("shock", data["emergency"])
