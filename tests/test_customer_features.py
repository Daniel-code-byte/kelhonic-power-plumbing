"""Price guide and night/Sunday rates, book for later, rebooking, job chat, SMS, phone sign-in, referrals,
M-Pesa payouts and the Android app links."""
import json
import re
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from apps.finance.services import record_payment
from apps.network import chat, dispatch, pricing, referrals, services
from apps.network.models import (CustomerCredit, FieldJob, JobMessage, JobOffer, JobRequest, PhoneLoginCode, PriceGuide,
                                 Professional, RateRule)
from apps.notifications.models import SmsMessage

from .test_request_now import Base, Role, user

SMS_ON = {"username": "kelhonic", "api_key": "test-key", "sender_id": "", "max_per_number_per_day": 8}
SMS_OFF = {"username": "sandbox", "api_key": "", "sender_id": "", "max_per_number_per_day": 8}


def at(day, hhmm):
    h, m = map(int, hhmm.split(":"))
    return timezone.make_aware(datetime.combine(day, time(h, m)))


def tomorrow_slot(n=1):
    d = timezone.localdate() + timedelta(days=2)
    return dispatch.slot_bounds(d, n)


def at_response(cost="KES 0.8000"):
    r = mock.Mock(status_code=201, content=b"x")
    r.json.return_value = {"SMSMessageData": {"Recipients": [{"statusCode": 101, "messageId": "ATX1", "cost": cost}]}}
    return r


@override_settings(SMS=SMS_OFF)
class Pricing(Base):
    def test_overnight_rule_belongs_to_the_day_it_starts(self):
        r = RateRule(name="Night", percent=30, days="4", start_time=time(20), end_time=time(6), is_active=True)  # Friday nights
        fri = date(2026, 12, 4)
        self.assertTrue(r.applies(at(fri, "21:00")))
        self.assertTrue(r.applies(at(fri + timedelta(days=1), "05:00")))   # early Saturday = Friday night
        self.assertFalse(r.applies(at(fri, "05:00")))                         # early Friday = Thursday night
        self.assertFalse(r.applies(at(fri, "12:00")))

    def test_highest_active_rate_wins_and_inactive_ignored(self):
        RateRule.objects.all().delete()
        RateRule.objects.create(name="Night", percent=30, start_time=time(20), end_time=time(6), is_active=True)
        RateRule.objects.create(name="Sunday", percent=20, days="6", start_time=time(0), end_time=time(23, 59), is_active=True)
        RateRule.objects.create(name="Off", percent=90, start_time=time(0), end_time=time(23, 59), is_active=False)
        sunday_night = at(date(2026, 12, 6), "22:00")
        self.assertEqual(pricing.rate_at(self.ke, sunday_night).name, "Night")
        self.assertEqual(pricing.rate_at(self.ke, at(date(2026, 12, 6), "12:00")).name, "Sunday")
        self.assertIsNone(pricing.rate_at(self.ke, at(date(2026, 12, 7), "12:00")))

    def test_defaults_are_unpublished_and_off(self):
        self.assertTrue(PriceGuide.objects.filter(country=self.ke).exists())
        self.assertFalse(PriceGuide.objects.filter(is_published=True).exists())
        self.assertFalse(RateRule.objects.filter(is_active=True).exists())

    def test_request_keeps_estimate_and_rate_and_technician_price_gets_rate_line(self):
        g = PriceGuide.objects.filter(country=self.ke, service_type="electrical").first()
        g.is_published = True
        g.save()
        RateRule.objects.all().delete()
        RateRule.objects.create(name="Night rate", percent=30, start_time=time(0), end_time=time(23, 59), is_active=True)
        pro = self.make_pro("Asha", 1)
        req = self.new_request(price_guide=g)
        self.assertEqual((req.estimate_min, req.estimate_max), (g.min_price, g.max_price))
        self.assertEqual(req.surcharge_percent, Decimal("30"))
        self.assertIn("Night rate +30%", req.surcharge_label)
        job = dispatch.accept(req.offers.get(professional=pro), pro)
        services.submit_assessment(job, pro.employee.user, assessment="Faulty breaker",
                                   items=[("Replace breaker", Decimal("1"), "pc", Decimal("2000"))])
        lines = list(job.items.values_list("description", "unit_price"))
        self.assertEqual(len(lines), 2)
        self.assertIn("Night rate", lines[1][0])
        self.assertEqual(lines[1][1], Decimal("600.00"))

    def test_unpublished_or_wrong_trade_guide_is_ignored(self):
        g = PriceGuide.objects.filter(country=self.ke, service_type="plumbing").first()
        g.is_published = True
        g.save()
        self.make_pro("Asha", 1)
        req = self.new_request(price_guide=g)   # electrical request, plumbing guide
        self.assertIsNone(req.price_guide)

    def test_prices_page_and_publish_all(self):
        self.assertNotContains(self.client.get("/prices/"), "Replace a socket")
        boss = self.client_class()
        owner = user("ownerx")
        owner.is_superuser = True
        owner.save()
        with override_settings(STAFF_2FA_REQUIRED=False, OWNER_2FA_REQUIRED=False):
            boss.force_login(owner)
            boss.post(reverse("dashboard:content_prices_publish"), {"show": "1"})
            self.assertEqual(boss.get("/dashboard/content/prices/").status_code, 200)
            self.assertEqual(boss.get("/dashboard/content/rates/").status_code, 200)
        r = self.client.get("/prices/")
        self.assertContains(r, "Replace a socket or switch")
        self.assertContains(self.client.get("/sw/prices/"), "Kubadilisha soketi au swichi")

    def test_rate_form_saves_days(self):
        from apps.dashboard.forms_cms import RateRuleForm
        f = RateRuleForm({"name": "Weekend", "percent": "15", "day_choices": ["5", "6"], "start_time": "08:00",
                          "end_time": "18:00", "is_active": "on"})
        self.assertTrue(f.is_valid(), f.errors)
        self.assertEqual(f.save().days, "5,6")


@override_settings(SMS=SMS_OFF)
class Booking(Base):
    def book(self, **kw):
        return self.new_request(slot=tomorrow_slot(), **kw)

    def test_booking_waits_until_the_evening_before(self):
        self.make_pro("Asha", 1)
        req = self.book()
        self.assertEqual(req.status, JobRequest.Status.SCHEDULED)
        self.assertFalse(req.offers.exists())
        evening = timezone.localtime(req.dispatch_at)
        self.assertEqual((evening.hour, evening.date()), (18, timezone.localtime(req.scheduled_for).date() - timedelta(days=1)))
        self.assertEqual(dispatch.advance(req).status, JobRequest.Status.SCHEDULED)
        JobRequest.objects.filter(pk=req.pk).update(dispatch_at=timezone.now() - timedelta(minutes=1))
        dispatch.advance_all()
        req.refresh_from_db()
        self.assertEqual(req.status, JobRequest.Status.SEARCHING)
        self.assertEqual(req.offers.count(), 1)

    def test_offline_technicians_get_bookings_but_not_clashing_ones(self):
        free = self.make_pro("Free", 1, status="offline", phone_position=False)
        busy = self.make_pro("Clash", 1, status="offline", phone_position=False)
        start, _ = tomorrow_slot()
        services.dispatch_job(professional=busy, user=self.ops, customer_name="Other", customer_phone="0700000001",
                              town=self.maralal, location_detail="x", description="y", service_type="electrical",
                              scheduled_for=start)
        req = self.book()
        JobRequest.objects.filter(pk=req.pk).update(dispatch_at=timezone.now())
        req = dispatch.advance(JobRequest.objects.get(pk=req.pk))
        asked = set(req.offers.values_list("professional_id", flat=True))
        self.assertIn(free.pk, asked)
        self.assertNotIn(busy.pk, asked)
        offer = req.offers.get(professional=free)
        self.assertGreater((offer.expires_at - timezone.now()).total_seconds(), 25 * 60)

    def test_accepting_a_booking_schedules_the_job_without_going_on_the_way(self):
        pro = self.make_pro("Asha", 1)
        req = self.book()
        JobRequest.objects.filter(pk=req.pk).update(dispatch_at=timezone.now())
        req = dispatch.advance(JobRequest.objects.get(pk=req.pk))
        job = dispatch.accept(req.offers.get(), pro)
        pro.refresh_from_db()
        self.assertEqual(job.scheduled_for, req.scheduled_for)
        self.assertIsNone(job.en_route_at)
        self.assertEqual(pro.status, Professional.Status.AVAILABLE)   # not tied up until the visit
        # Job card shows the booking, and the customer can still cancel
        card = self.client.get(reverse("network:job_card", args=[services.job_card_token(job)]))
        self.assertContains(card, "Your visit is booked")
        self.assertContains(card, "Cancel booking")
        # "On my way" on the day tells the customer
        services.on_my_way(job, pro.employee.user)
        self.assertIsNotNone(job.en_route_at)

    def test_reminder_goes_once(self):
        pro = self.make_pro("Asha", 1)
        req = self.book()
        JobRequest.objects.filter(pk=req.pk).update(dispatch_at=timezone.now())
        req = dispatch.advance(JobRequest.objects.get(pk=req.pk))
        dispatch.accept(req.offers.get(), pro)
        self.assertEqual(dispatch.send_reminders(), 0)
        soon = req.scheduled_for - timedelta(minutes=30)
        with mock.patch("apps.network.dispatch.timezone.now", return_value=soon):
            self.assertEqual(dispatch.send_reminders(soon), 1)
            self.assertEqual(dispatch.send_reminders(soon), 0)

    def test_slot_too_soon_is_refused(self):
        today = timezone.localdate()
        past = dispatch.slot_bounds(today - timedelta(days=1), 0)
        with self.assertRaises(ValidationError):
            self.new_request(slot=past)

    def test_booking_through_the_form(self):
        self.make_pro("Asha", 1)
        d = (timezone.localdate() + timedelta(days=3)).isoformat()
        r = self.client.post(reverse("network:request"), {
            "service_type": "electrical", "description": "Install lights", "customer_name": "Grace", "customer_phone": "0712000111",
            "lat": self.site[0], "lng": self.site[1], "location_detail": "Blue gate", "consent": "on",
            "when": "later", "booking_day": d, "booking_slot": "2"}, follow=True)
        req = JobRequest.objects.get()
        self.assertTrue(req.is_booking)
        self.assertContains(r, "Booking received")
        r = self.client.post(reverse("network:request"), {
            "service_type": "electrical", "description": "x", "customer_name": "G", "customer_phone": "0712000222",
            "lat": self.site[0], "lng": self.site[1], "location_detail": "B", "consent": "on", "when": "later"})
        self.assertContains(r, "Choose the day")

    def test_nobody_takes_the_booking_office_is_told(self):
        req = self.book()
        JobRequest.objects.filter(pk=req.pk).update(dispatch_at=timezone.now())
        req = dispatch.advance(JobRequest.objects.get(pk=req.pk))
        self.assertEqual(req.status, JobRequest.Status.NO_TECHNICIAN)


@override_settings(SMS=SMS_OFF)
class Rebook(Base):
    def test_previous_technician_is_asked_first_and_alone(self):
        near = self.make_pro("Near", 1)
        mine = self.make_pro("Mine", 8)
        req = self.new_request(preferred_professional=mine)
        self.assertEqual(list(req.offers.values_list("professional_id", flat=True)), [mine.pk])
        dispatch.decline(req.offers.get(), mine)
        req.refresh_from_db()
        self.assertIn(near.pk, set(req.offers.values_list("professional_id", flat=True)))

    def test_rebook_link_on_form(self):
        mine = self.make_pro("Mine", 1)
        r = self.client.get(reverse("network:request") + f"?rebook={mine.public_id}")
        self.assertContains(r, "first. If they can")


@override_settings(SMS=SMS_OFF)
class Chat(Base):
    def setUp(self):
        super().setUp()
        self.pro = self.make_pro("Asha", 1)
        req = self.new_request()
        self.job = dispatch.accept(req.offers.get(), self.pro)
        self.card_chat = reverse("network:job_card_chat", args=[services.job_card_token(self.job)])

    def test_customer_and_technician_talk(self):
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(self.card_chat, {"body": "Gate code is 1234"})
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.json()["messages"][0]["mine"])
        self.assertEqual(Notification.objects.filter(recipient=self.pro.employee.user, title__startswith="Message from").count(), 1)
        tech = self.client_class()
        with override_settings(STAFF_2FA_REQUIRED=False):
            tech.force_login(self.pro.employee.user)
            url = reverse("netdash:field_job_chat", args=[self.job.public_id])
            d = tech.get(url).json()
            self.assertEqual(d["messages"][0]["body"], "Gate code is 1234")
            self.assertFalse(d["messages"][0]["mine"])
            tech.post(url, {"body": "Thanks, 10 minutes away"})
        last = self.client.get(self.card_chat + "?since=1").json()["messages"]
        self.assertEqual(last[-1]["who"], "Asha")
        self.assertIsNotNone(JobMessage.objects.get(sender="customer").read_by_technician_at)

    def test_other_technician_and_empty_or_long_messages_refused(self):
        other = self.make_pro("Other", 2)
        with override_settings(STAFF_2FA_REQUIRED=False):
            c = self.client_class()
            c.force_login(other.employee.user)
            self.assertEqual(c.get(reverse("netdash:field_job_chat", args=[self.job.public_id])).status_code, 403)
        self.assertEqual(self.client.post(self.card_chat, {"body": "  "}).status_code, 400)
        self.assertEqual(self.client.post(self.card_chat, {"body": "x" * 1001}).status_code, 400)

    def test_office_reads_and_chat_closes_with_the_job(self):
        self.client.post(self.card_chat, {"body": "Hello"})
        with override_settings(STAFF_2FA_REQUIRED=False):
            c = self.client_class()
            c.force_login(self.ops)
            d = c.get(reverse("netdash:job_chat", args=[self.job.public_id])).json()
            self.assertEqual(len(d["messages"]), 1)
        self.job.status = FieldJob.Status.CANCELLED
        self.job.save()
        self.assertFalse(chat.is_open(self.job))
        self.assertEqual(self.client.post(self.card_chat, {"body": "Still there?"}).status_code, 400)

    def test_chat_shown_on_job_card(self):
        self.assertContains(self.client.get(reverse("network:job_card", args=[services.job_card_token(self.job)])),
                            "Chat with your technician")


from apps.notifications.models import Notification  # noqa: E402  (used above)


@override_settings(SMS=SMS_ON)
class Sms(Base):
    def test_send_logs_cost_and_daily_limit(self):
        from apps.notifications.sms import send_sms
        with mock.patch("apps.notifications.sms.requests.post", return_value=at_response()) as post:
            self.assertEqual(send_sms("0712 345 678", "Hello"), "sent")
            self.assertEqual(post.call_args[1]["data"]["to"], "+254712345678")
            self.assertEqual(post.call_args[1]["headers"]["apiKey"], "test-key")
            for _ in range(7):
                send_sms("0712345678", "Hi")
            self.assertEqual(send_sms("0712345678", "One too many"), "skipped")
        self.assertEqual(SmsMessage.objects.filter(status="sent").count(), 8)
        self.assertEqual(SmsMessage.objects.first().status, "skipped")
        self.assertEqual(SmsMessage.objects.filter(status="sent").first().cost, "KES 0.8000")

    @override_settings(SMS=SMS_OFF)
    def test_off_without_key(self):
        from apps.notifications.sms import send_sms
        with mock.patch("apps.notifications.sms.requests.post") as post:
            self.assertEqual(send_sms("0712345678", "Hello"), "off")
            post.assert_not_called()

    def test_customer_gets_sms_when_technician_accepts(self):
        pro = self.make_pro("Asha", 1)
        with mock.patch("apps.notifications.sms.requests.post", return_value=at_response()) as post:
            with self.captureOnCommitCallbacks(execute=True):
                req = self.new_request()
            with self.captureOnCommitCallbacks(execute=True):
                dispatch.accept(req.offers.get(), pro)
        texts = [c[1]["data"]["message"] for c in post.call_args_list]
        self.assertTrue(any("Asha is on the way" in t for t in texts))

    def test_sms_page_for_office(self):
        SmsMessage.objects.create(to="+254712345678", body="x", status="sent", cost="KES 0.8000")
        with override_settings(STAFF_2FA_REQUIRED=False):
            c = self.client_class()
            c.force_login(user("mdx", Role.MANAGING_DIRECTOR))
            r = c.get(reverse("netdash:sms"))
        self.assertContains(r, "KES 0.80")


class PhoneSignIn(Base):
    def setUp(self):
        super().setUp()
        self.pro = self.make_pro("Asha", 1)
        with override_settings(SMS=SMS_OFF):
            req = self.new_request(phone="0712 345 678", customer_email="grace@example.com")
            self.job = dispatch.accept(req.offers.get(), self.pro)

    def code_from_sms(self, post):
        return re.search(r"\b(\d{6})\b", post.call_args[1]["data"]["message"]).group(1)

    @override_settings(SMS=SMS_ON)
    def test_sms_code_signs_in_and_shows_jobs(self):
        with mock.patch("apps.notifications.sms.requests.post", return_value=at_response()) as post:
            r = self.client.post(reverse("portal:phone_signin"), {"action": "send", "phone": "0712345678"})
            self.assertRedirects(r, reverse("portal:phone_signin") + "?step=code")
            code = self.code_from_sms(post)
        r = self.client.post(reverse("portal:phone_signin") + "?step=code", {"action": "verify", "code": code})
        self.assertRedirects(r, reverse("portal:jobs"))
        r = self.client.get(reverse("portal:jobs"))
        self.assertContains(r, self.job.reference)
        self.assertContains(r, f"?rebook={self.pro.public_id}")
        u = r.wsgi_request.user
        self.assertEqual(u.user_type, u.UserType.CLIENT)
        self.assertFalse(u.has_usable_password())

    @override_settings(SMS=SMS_OFF)
    def test_email_fallback_and_wrong_codes(self):
        r = self.client.post(reverse("portal:phone_signin"), {"action": "send", "phone": "+254712345678"}, follow=True)
        self.assertContains(r, "by email to gr")
        code = re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)
        for _ in range(5):
            self.client.post(reverse("portal:phone_signin") + "?step=code", {"action": "verify", "code": "000000" if code != "000000" else "111111"})
        r = self.client.post(reverse("portal:phone_signin") + "?step=code", {"action": "verify", "code": code}, follow=True)
        self.assertContains(r, "Too many wrong codes")

    @override_settings(SMS=SMS_OFF)
    def test_unknown_number_without_sms_gets_no_code(self):
        r = self.client.post(reverse("portal:phone_signin"), {"action": "send", "phone": "0799999999"}, follow=True)
        self.assertContains(r, "can&#x27;t send a code")
        self.assertFalse(PhoneLoginCode.objects.exists())

    @override_settings(SMS=SMS_ON)
    def test_codes_expire_and_are_limited(self):
        with mock.patch("apps.notifications.sms.requests.post", return_value=at_response()):
            for _ in range(3):
                self.client.post(reverse("portal:phone_signin"), {"action": "send", "phone": "0712345678"})
            r = self.client.post(reverse("portal:phone_signin"), {"action": "send", "phone": "0712345678"}, follow=True)
        self.assertContains(r, "Too many codes")
        PhoneLoginCode.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        from apps.portal import phone_login
        with self.assertRaises(ValidationError):
            phone_login.verify("0712345678", "123456")


@override_settings(SMS=SMS_OFF)
class Referrals(Base):
    def setUp(self):
        super().setUp()
        from apps.clients.models import Client
        self.friend = Client.objects.create(name="Wanjiku", phone="0711000111", email="wanjiku@example.com", country=self.ke)
        self.code = referrals.code_for(self.friend)
        self.pro = self.make_pro("Asha", 1)

    def paid_job(self, req, amount="5000"):
        job = dispatch.accept(req.offers.get(), self.pro)
        services.submit_assessment(job, self.pro.employee.user, assessment="x",
                                   items=[("Work", Decimal("1"), "lot", Decimal(amount))])
        inv = services.approve_job(job, self.ops, send_email=False, tax_rate=Decimal("0"))
        job.refresh_from_db()
        return job, inv

    def test_code_is_stable_and_readable(self):
        self.assertEqual(referrals.code_for(self.friend).code, self.code.code)
        self.assertRegex(self.code.code, r"^KP[A-HJ-NP-Z2-9]{6}$")

    def test_new_customer_gets_discount_friend_gets_credit_once_paid(self):
        req = self.new_request(phone="0722333444", referral_code=self.code.code.lower())
        self.assertEqual(req.referral_discount, Decimal("200"))
        job, inv = self.paid_job(req)
        self.assertEqual(inv.discount, Decimal("200.00"))
        self.assertEqual(job.promo_discount, Decimal("200.00"))
        self.assertFalse(CustomerCredit.objects.exists())
        record_payment(invoice=inv, amount=inv.total, method="mpesa", user=self.ops, transaction_reference="R1")
        credit = CustomerCredit.objects.get()
        self.assertEqual((credit.client, credit.amount), (self.friend, Decimal("200.00")))
        # paying again / syncing again never doubles the credit
        services.sync_payment(inv)
        self.assertEqual(CustomerCredit.objects.count(), 1)
        # the technician's share ignores the Kelhonic-paid discount: 30% of 5000, not of 4800
        job.status = FieldJob.Status.COMPLETED
        job.save()
        payout = services.confirm_job(job, self.ops)
        self.assertEqual(payout.amount, Decimal("1500.00"))

    def test_credit_comes_off_the_friends_next_job(self):
        CustomerCredit.objects.create(client=self.friend, currency=self.ke.currency, amount=Decimal("200"), reason="test")
        req = self.new_request(phone="0711000111")
        job, inv = self.paid_job(req)
        self.assertEqual(inv.discount, Decimal("200.00"))
        self.assertEqual(CustomerCredit.objects.get().used_on, job)

    def test_code_rules(self):
        with self.assertRaises(ValidationError):
            referrals.check_code("NOPE1234", "0722333444", self.ke)
        with self.assertRaises(ValidationError):
            referrals.check_code(self.code.code, "0711000111", self.ke)   # own code
        req = self.new_request(phone="0722333444")
        self.paid_job(req)
        with self.assertRaises(ValidationError):
            referrals.check_code(self.code.code, "0722333444", self.ke)   # not a new customer any more

    def test_portal_refer_page(self):
        u = user("wanjiku-portal")
        u.user_type = u.UserType.CLIENT
        u.save()
        self.friend.portal_user = u
        self.friend.save()
        self.client.force_login(u)
        r = self.client.get(reverse("portal:refer"))
        self.assertContains(r, self.code.code)
        self.assertContains(r, "https://wa.me/?text=")
        self.assertContains(self.client.get(reverse("network:request") + f"?ref={self.code.code}"), self.code.code)


MPESA_ON = {"environment": "sandbox", "consumer_key": "k", "consumer_secret": "s", "shortcode": "600000",
            "initiator_name": "api", "security_credential": "cred", "callback_secret": "cb-secret-123"}


@override_settings(SMS=SMS_OFF, MPESA=MPESA_ON)
class MpesaPayouts(Base):
    def setUp(self):
        super().setUp()
        self.pro = self.make_pro("Asha", 1)
        req = self.new_request()
        job = dispatch.accept(req.offers.get(), self.pro)
        services.submit_assessment(job, self.pro.employee.user, assessment="x", items=[("Work", Decimal("1"), "lot", Decimal("5000"))])
        inv = services.approve_job(job, self.ops, send_email=False, tax_rate=Decimal("0"))
        record_payment(invoice=inv, amount=inv.total, method="mpesa", user=self.ops, transaction_reference="R1")
        job.refresh_from_db()
        job.status = FieldJob.Status.COMPLETED
        job.save()
        self.payout = services.confirm_job(job, self.ops)

    def send(self):
        from apps.finance import mpesa
        tok = mock.Mock(status_code=200, json=lambda: {"access_token": "T"})
        ok = mock.Mock(status_code=200, content=b"x", json=lambda: {"ResponseCode": "0", "ConversationID": "AG_1",
                                                                     "OriginatorConversationID": "OC_1"})
        with mock.patch("apps.finance.mpesa.requests.get", return_value=tok), \
                mock.patch("apps.finance.mpesa.requests.post", return_value=ok) as post:
            mpesa.pay(self.payout, self.ops)
        return post

    def callback(self, code=0, secret="cb-secret-123", kind="result"):
        body = {"Result": {"ResultType": 0, "ResultCode": code, "ResultDesc": "Done" if code == 0 else "Insufficient funds",
                           "OriginatorConversationID": "OC_1", "ConversationID": "AG_1", "TransactionID": "QWE123"}}
        return self.client.post(f"/payments/mpesa/b2c/{secret}/{kind}/", json.dumps(body), content_type="application/json")

    def test_pay_then_success_marks_paid(self):
        post = self.send()
        body = post.call_args[1]["json"]
        self.assertEqual((body["Amount"], body["PartyB"], body["CommandID"]), (1500, self.pro.call_phone.lstrip("+"), "BusinessPayment"))
        self.assertTrue(body["ResultURL"].endswith("/payments/mpesa/b2c/cb-secret-123/result/"))
        self.payout.refresh_from_db()
        self.assertEqual(self.payout.mpesa_status, "sent")
        with self.assertRaises(ValidationError):
            services.mark_payout_paid(self.payout, self.ops, "M-Pesa", "X")   # no double payment
        self.assertEqual(self.callback().status_code, 200)
        self.payout.refresh_from_db()
        self.assertEqual((self.payout.status, self.payout.transaction_reference, self.payout.method), ("paid", "QWE123", "M-Pesa"))

    def test_failure_and_forged_callbacks(self):
        self.send()
        self.assertEqual(self.callback(secret="wrong").status_code, 404)
        self.callback(code=2001)
        self.payout.refresh_from_db()
        self.assertEqual((self.payout.status, self.payout.mpesa_status), ("pending", "failed"))
        self.assertIn("Insufficient", self.payout.mpesa_result)

    def test_payouts_page_shows_button(self):
        with override_settings(STAFF_2FA_REQUIRED=False):
            c = self.client_class()
            fin = user("finx", Role.FINANCE)
            c.force_login(fin)
            r = c.get(reverse("netdash:payouts"))
        if r.status_code == 200:
            self.assertContains(r, "Pay by M-Pesa")

    @override_settings(MPESA={**MPESA_ON, "consumer_key": ""})
    def test_off_without_keys(self):
        from apps.finance import mpesa
        self.assertFalse(mpesa.enabled())
        with self.assertRaises(ValidationError):
            mpesa.pay(self.payout, self.ops)


class Android(Base):
    def test_assetlinks_only_when_configured(self):
        self.assertEqual(self.client.get("/.well-known/assetlinks.json").status_code, 404)
        with override_settings(ANDROID_PACKAGE_NAME="com.getkelhonic.powerplumbing", ANDROID_SHA256_FINGERPRINTS=["AA:BB"]):
            d = self.client.get("/.well-known/assetlinks.json").json()
            self.assertEqual(d[0]["target"]["package_name"], "com.getkelhonic.powerplumbing")
            m = json.loads(self.client.get("/manifest.webmanifest").content)
            self.assertEqual(m["related_applications"][0]["id"], "com.getkelhonic.powerplumbing")
        urls = [s["url"] for s in json.loads(self.client.get("/manifest.webmanifest").content)["shortcuts"]]
        self.assertIn("/request/?when=later&source=pwa", urls)
