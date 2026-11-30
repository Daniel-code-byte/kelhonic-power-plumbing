"""Request a technician now: nearest available technicians, first to accept, hand-over, alerts and the live map."""
import json
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import CustomUser, Role
from apps.core.models import CountryConfiguration
from apps.employees.models import Department, Employee
from apps.network import dispatch, services
from apps.network.models import FieldJob, JobOffer, JobRequest, Professional, ServiceArea, Town
from apps.notifications.models import Notification

PW = "Str0ng-Test-Passw0rd!"
KM = 1 / 111.0   # roughly one kilometre of latitude
COUNTER = [0]


def user(username, role=None):
    return CustomUser.objects.create_user(username, f"{username}@example.com", PW,
                                          role=Role.objects.get(code=role) if role else None, first_name=username.title())


@override_settings(VAPID_PUBLIC_KEY="", VAPID_PRIVATE_KEY="", SITE_URL="https://kelhonic.test")
class Base(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("load_initial_content", verbosity=0)
        cls.ke = CountryConfiguration.objects.get(code="KE")
        cls.maralal = Town.objects.get(name="Maralal")
        cls.ops = user("opsman", Role.OPERATIONS_MANAGER)
        cls.dept = Department.objects.get(code="electrical")

    def setUp(self):
        cache.clear()
        self.site = self.maralal.point

    def make_pro(self, name, km=1.0, profession="electrician", status="available", phone_position=True):
        COUNTER[0] += 1
        n = COUNTER[0]
        u = user(f"tech{n}", Role.ELECTRICAL if profession != "plumber" else Role.PLUMBING)
        emp = Employee.objects.create(full_name=name, phone=f"0704{n:06d}", department=self.dept, position="Technician",
                                      country=self.ke, work_location="Maralal", employment_date=timezone.localdate(), user=u)
        pro = Professional.objects.create(employee=emp, display_name=name, profession=profession,
                                          call_phone=f"+254704{n:06d}", is_approved=True, consent_given=True)
        ServiceArea.objects.create(professional=pro, town=self.maralal, radius_km=40)
        if status:
            pro.set_status(status)
        if phone_position:
            pro.last_lat = Decimal(str(round(self.site[0] + km * KM, 6)))
            pro.last_lng = Decimal(str(round(self.site[1], 6)))
            pro.last_located_at = timezone.now()
            pro.save(update_fields=["last_lat", "last_lng", "last_located_at"])
        return pro

    def new_request(self, service="electrical", phone="0712345678", **kw):
        data = dict(service_type=service, description="No power in the kitchen", customer_name="Grace Wanjiru",
                    customer_phone=phone, lat=self.site[0], lng=self.site[1], location_detail="Blue gate opposite Tower Sacco")
        data.update(kw)
        return dispatch.create_request(**data)

    def expire(self, req):
        req.offers.filter(status=JobOffer.Status.PENDING).update(expires_at=timezone.now() - timedelta(seconds=1))
        return dispatch.advance(req)


class Matching(Base):
    def test_nearest_three_available_electricians_are_asked_together(self):
        a, b, c, d = (self.make_pro(n, km) for n, km in [("A", 1), ("B", 2), ("C", 3), ("D", 4)])
        self.make_pro("Plumber", 0.5, profession="plumber")
        self.make_pro("Off duty", 0.5, status="offline")
        self.make_pro("Busy", 0.5, status="busy")
        req = self.new_request()
        asked = list(req.offers.order_by("distance_km").values_list("professional__display_name", flat=True))
        self.assertEqual(asked, ["A", "B", "C"])
        self.assertTrue(all(o.expires_at > timezone.now() for o in req.offers.all()))
        self.assertEqual(req.round, 1)

    def test_both_trades_technician_matches_either_service(self):
        self.make_pro("Allrounder", 1, profession="both")
        req = self.new_request(service="plumbing")
        self.assertEqual(req.offers.get().professional.display_name, "Allrounder")

    def test_phone_position_beats_service_area(self):
        near_phone = self.make_pro("Near phone", 0.8)
        far_phone = self.make_pro("Far phone", 12)
        req = self.new_request()
        offers = {o.professional_id: o for o in req.offers.all()}
        self.assertTrue(offers[near_phone.pk].distance_from_live)
        self.assertLess(offers[near_phone.pk].distance_km, offers[far_phone.pk].distance_km)

    def test_stale_phone_position_falls_back_to_service_area(self):
        pro = self.make_pro("Stale", 50)
        pro.last_located_at = timezone.now() - timedelta(hours=2)
        pro.save(update_fields=["last_located_at"])
        offer = self.new_request().offers.get()
        self.assertFalse(offer.distance_from_live)

    def test_technician_holding_another_offer_is_skipped(self):
        only = self.make_pro("Only one", 1)
        self.new_request(phone="0711111111")
        second = self.new_request(phone="0722222222")
        self.assertFalse(second.offers.filter(professional=only).exists())

    def test_outside_our_map_is_refused(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            self.new_request(lat=-33.9, lng=18.4)   # Cape Town

    def test_one_open_request_per_phone(self):
        from django.core.exceptions import ValidationError
        self.make_pro("A", 1)
        self.new_request()
        with self.assertRaises(ValidationError):
            self.new_request(phone="+254 712 345 678")


class FirstToAccept(Base):
    def test_first_acceptance_wins_and_creates_the_job(self):
        a, b = self.make_pro("A", 1), self.make_pro("B", 2)
        req = self.new_request(customer_email="grace@example.com")
        job = dispatch.accept(req.offers.get(professional=b), b)
        req.refresh_from_db()
        self.assertEqual(req.status, JobRequest.Status.ACCEPTED)
        self.assertEqual(req.accepted_by, b)
        self.assertEqual(job.source, "booking")
        self.assertEqual(job.professional, b)
        self.assertEqual(job.status, FieldJob.Status.ASSIGNED)
        self.assertIsNotNone(job.en_route_at)
        self.assertEqual((job.site_lat, job.site_lng), (req.lat, req.lng))
        self.assertEqual(req.offers.get(professional=a).status, JobOffer.Status.WITHDRAWN)
        b.refresh_from_db()
        self.assertEqual(b.status, Professional.Status.BUSY)

    def test_second_acceptance_is_refused(self):
        from django.core.exceptions import ValidationError
        a, b = self.make_pro("A", 1), self.make_pro("B", 2)
        req = self.new_request()
        dispatch.accept(req.offers.get(professional=a), a)
        with self.assertRaises(ValidationError):
            dispatch.accept(req.offers.get(professional=b), b)
        self.assertEqual(FieldJob.objects.count(), 1)

    def test_expired_offer_cannot_be_accepted(self):
        from django.core.exceptions import ValidationError
        a = self.make_pro("A", 1)
        req = self.new_request()
        offer = req.offers.get()
        JobOffer.objects.filter(pk=offer.pk).update(expires_at=timezone.now() - timedelta(seconds=1))
        with self.assertRaises(ValidationError):
            dispatch.accept(offer, a)

    def test_cannot_accept_someone_elses_offer(self):
        from django.core.exceptions import ValidationError
        a, b = self.make_pro("A", 1), self.make_pro("B", 2)
        req = self.new_request()
        with self.assertRaises(ValidationError):
            dispatch.accept(req.offers.get(professional=a), b)


class HandOver(Base):
    @override_settings(REQUEST_NOW={"offer_seconds": 75, "per_round": 2, "radii_km": [15, 30, 60, 120],
                                     "location_fresh_minutes": 20, "near_alert_minutes": 3})
    def test_no_answer_moves_to_the_next_nearest(self):
        names = ["A", "B", "C", "D"]
        for i, n in enumerate(names):
            self.make_pro(n, i + 1)
        req = self.new_request()
        self.assertEqual(set(req.offers.filter(round=1).values_list("professional__display_name", flat=True)), {"A", "B"})
        req = self.expire(req)
        self.assertEqual(req.round, 2)
        self.assertEqual(set(req.offers.filter(round=2).values_list("professional__display_name", flat=True)), {"C", "D"})
        self.assertEqual(req.offers.filter(status=JobOffer.Status.EXPIRED).count(), 2)

    def test_search_widens_when_nobody_is_close(self):
        self.make_pro("Near", 2)
        self.make_pro("Far", 25)          # outside 15 km, inside 30 km
        req = self.new_request()
        self.assertEqual(req.offers.get(round=1).professional.display_name, "Near")
        req = self.expire(req)
        self.assertEqual(req.offers.get(round=2).professional.display_name, "Far")

    def test_declining_asks_the_next_technician_straight_away(self):
        a = self.make_pro("A", 1)
        for n in ("B", "C", "D"):
            self.make_pro(n, 2)
        req = self.new_request()
        pending_before = req.offers.filter(status=JobOffer.Status.PENDING).count()
        for o in list(req.offers.filter(status=JobOffer.Status.PENDING)):
            dispatch.decline(o, o.professional)
        req.refresh_from_db()
        self.assertEqual(pending_before, 3)
        self.assertEqual(req.round, 2)
        self.assertTrue(req.offers.filter(round=2, status=JobOffer.Status.PENDING).exists())

    def test_nobody_free_alerts_the_office(self):
        with self.captureOnCommitCallbacks(execute=True):
            req = self.new_request()
        self.assertEqual(req.status, JobRequest.Status.NO_TECHNICIAN)
        self.assertTrue(Notification.objects.filter(recipient=self.ops, title__contains=req.reference).exists())

    def test_everyone_ignores_it_then_office_is_alerted(self):
        self.make_pro("A", 1)
        req = self.new_request()
        for _ in range(5):
            req = self.expire(req)
        self.assertEqual(req.status, JobRequest.Status.NO_TECHNICIAN)
        self.assertIsNotNone(req.closed_at)

    def test_monitor_moves_unwatched_requests_along(self):
        self.make_pro("A", 1)
        self.make_pro("B", 20)
        req = self.new_request()
        req.offers.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(dispatch.advance_all(), 1)
        req.refresh_from_db()
        self.assertEqual(req.round, 2)


class Cancelling(Base):
    def test_customer_cancels_while_searching(self):
        self.make_pro("A", 1)
        req = dispatch.cancel(self.new_request())
        self.assertEqual(req.status, JobRequest.Status.CANCELLED)
        self.assertFalse(req.offers.filter(status=JobOffer.Status.PENDING).exists())

    def test_cancel_after_accept_frees_the_technician(self):
        a = self.make_pro("A", 1)
        req = self.new_request()
        job = dispatch.accept(req.offers.get(), a)
        dispatch.cancel(req)
        job.refresh_from_db(); a.refresh_from_db()
        self.assertEqual(job.status, FieldJob.Status.CANCELLED)
        self.assertEqual(a.status, Professional.Status.AVAILABLE)

    def test_no_online_cancel_after_arrival(self):
        from django.core.exceptions import ValidationError
        a = self.make_pro("A", 1)
        req = self.new_request()
        job = dispatch.accept(req.offers.get(), a)
        services.check_in(job, a.employee.user, lat=self.site[0], lng=self.site[1])
        with self.assertRaises(ValidationError):
            dispatch.cancel(JobRequest.objects.get(pk=req.pk))


class Privacy(Base):
    def test_going_offline_forgets_the_phone_position(self):
        a = self.make_pro("A", 1)
        a.set_status("offline")
        a.refresh_from_db()
        self.assertIsNone(a.last_lat)
        self.assertIsNone(a.last_located_at)

    def test_position_only_stored_while_available(self):
        a = self.make_pro("A", 1, status="busy", phone_position=False)
        self.assertFalse(dispatch.update_position(a, self.site[0], self.site[1]))
        a.set_status("available")
        self.assertTrue(dispatch.update_position(a, self.site[0], self.site[1]))

    def test_offer_hides_customer_phone_and_exact_address(self):
        a = self.make_pro("A", 1)
        self.new_request()
        self.client.force_login(a.employee.user)
        data = self.client.get(reverse("netdash:field_offers")).json()
        self.assertEqual(len(data["offers"]), 1)
        blob = json.dumps(data)
        self.assertNotIn("0712345678", blob)
        self.assertNotIn("Tower Sacco", blob)
        self.assertNotIn("Grace", blob)


class Alerts(Base):
    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv")
    def test_technician_gets_an_urgent_phone_alert(self):
        a = self.make_pro("A", 1)
        with mock.patch("apps.notifications.services.send_push") as push, self.captureOnCommitCallbacks(execute=True):
            self.new_request()
        kw = push.call_args.kwargs
        self.assertTrue(kw["urgent"])
        self.assertEqual(kw["tag"], "kp-offer")
        self.assertEqual(push.call_args.args[0], [a.employee.user])

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv")
    def test_customer_alerted_on_accept_near_and_arrival(self):
        a = self.make_pro("A", 3)
        req = self.new_request(customer_email="grace@example.com")
        dispatch.save_customer_push(req, "https://push.example/abc", "key", "auth")
        with mock.patch("apps.notifications.services.deliver_push", return_value="sent") as push, \
                self.captureOnCommitCallbacks(execute=True):
            job = dispatch.accept(req.offers.get(), a)
        self.assertIn("is on the way", json.loads(push.call_args.args[3])["title"])
        self.assertTrue(any("on the way" in m.subject for m in mail.outbox))
        with mock.patch("apps.notifications.services.deliver_push", return_value="sent") as push, \
                self.captureOnCommitCallbacks(execute=True):
            services.live_update(job, self.site[0] + 0.3 * KM, self.site[1])       # ~0.4 km by road: almost there
            services.live_update(job, self.site[0] + 0.2 * KM, self.site[1])       # only one "almost there"
            services.check_in(job, a.employee.user, lat=self.site[0], lng=self.site[1])
        titles = [json.loads(c.args[3])["title"] for c in push.call_args_list]
        self.assertEqual(titles, ["Your technician is almost there", "Your technician has arrived"])

    @override_settings(VAPID_PUBLIC_KEY="pub", VAPID_PRIVATE_KEY="priv")
    def test_dead_customer_subscription_is_forgotten(self):
        a = self.make_pro("A", 1)
        req = self.new_request()
        dispatch.save_customer_push(req, "https://push.example/abc", "key", "auth")
        with mock.patch("apps.notifications.services.deliver_push", return_value="gone"), self.captureOnCommitCallbacks(execute=True):
            dispatch.accept(req.offers.get(), a)
        req.refresh_from_db()
        self.assertEqual(req.push_endpoint, "")


class CustomerPages(Base):
    def form(self, **kw):
        d = {"service_type": "electrical", "description": "Sockets dead", "location_detail": "Blue gate", "customer_name": "Grace",
             "customer_phone": "0712345678", "lat": f"{self.site[0]:.6f}", "lng": f"{self.site[1]:.6f}", "acc": "12",
             "consent": "on", "website": ""}
        d.update(kw)
        return d

    def test_form_needs_a_location(self):
        r = self.client.post(reverse("network:request"), self.form(lat="", lng=""))
        self.assertContains(r, "Use my location")
        self.assertEqual(JobRequest.objects.count(), 0)

    def test_form_needs_consent(self):
        self.client.post(reverse("network:request"), self.form(consent=""))
        self.assertEqual(JobRequest.objects.count(), 0)

    def test_send_then_watch_then_follow_the_technician(self):
        a = self.make_pro("A", 1)
        r = self.client.post(reverse("network:request"), self.form())
        req = JobRequest.objects.get()
        self.assertRedirects(r, req.get_absolute_url())
        page = self.client.get(req.get_absolute_url())
        self.assertContains(page, "Finding your technician")
        poll = self.client.get(reverse("network:request_poll", args=[req.token])).json()
        self.assertEqual((poll["status"], poll["asking"], poll["round"]), ("searching", 1, 1))
        dispatch.accept(req.offers.get(), a)
        poll = self.client.get(reverse("network:request_poll", args=[req.token])).json()
        self.assertEqual(poll["status"], "accepted")
        self.assertTrue(poll["job_card"])
        card = self.client.get(req.get_absolute_url(), follow=True)
        self.assertContains(card, "Your technician is on the way")

    def test_wrong_token_is_404(self):
        self.assertEqual(self.client.get(reverse("network:request_status", args=["nope"])).status_code, 404)

    def test_customer_can_turn_on_alerts_without_an_account(self):
        self.make_pro("A", 1)
        req = self.new_request()
        r = self.client.post(reverse("network:request_push", args=[req.token]),
                             json.dumps({"endpoint": "https://push.example/x", "keys": {"p256dh": "k", "auth": "a"}}),
                             content_type="application/json")
        self.assertEqual(r.json(), {"ok": True})
        req.refresh_from_db()
        self.assertEqual(req.push_endpoint, "https://push.example/x")

    def test_rate_limited(self):
        with override_settings(FORM_RATE_LIMITS={"job_request": (1, 3600), "job_request_poll": (900, 3600)}):
            self.client.post(reverse("network:request"), self.form(customer_phone="0711111111"))
            r = self.client.post(reverse("network:request"), self.form(customer_phone="0722222222"))
        self.assertContains(r, "Too many requests")
        self.assertEqual(JobRequest.objects.count(), 1)

    def test_buttons_on_find_and_home(self):
        self.assertContains(self.client.get(reverse("network:find")), reverse("network:request"))
        self.assertContains(self.client.get(reverse("website:home")), reverse("network:request"))


class TechnicianApp(Base):
    def test_accept_from_the_field_app(self):
        a = self.make_pro("A", 1)
        req = self.new_request()
        self.client.force_login(a.employee.user)
        home = self.client.get(reverse("netdash:field"))
        self.assertContains(home, "Waiting for customer requests near you")
        offer = req.offers.get()
        r = self.client.post(reverse("netdash:offer_accept", args=[offer.pk]), HTTP_ACCEPT="application/json")
        self.assertTrue(r.json()["ok"])
        job = FieldJob.objects.get()
        self.assertEqual(r.json()["url"], reverse("netdash:field_job", args=[job.public_id]))
        page = self.client.get(r.json()["url"])
        self.assertContains(page, "0712345678")   # now they see the customer's phone

    def test_cannot_touch_another_technicians_offer(self):
        a, b = self.make_pro("A", 1), self.make_pro("B", 50, phone_position=False)
        req = self.new_request()
        self.client.force_login(b.employee.user)
        r = self.client.post(reverse("netdash:offer_accept", args=[req.offers.get(professional=a).pk]))
        self.assertEqual(r.status_code, 403)

    def test_position_reported_by_the_app(self):
        a = self.make_pro("A", 1, phone_position=False)
        self.client.force_login(a.employee.user)
        r = self.client.post(reverse("netdash:field_offers"), {"lat": "1.0965", "lng": "36.6981"})
        self.assertTrue(r.json()["located"])
        a.refresh_from_db()
        self.assertEqual(a.last_lat, Decimal("1.096500"))


class OfficeView(Base):
    def test_list_and_detail(self):
        boss = user("boss", Role.SUPER_ADMIN)
        req = self.new_request()   # nobody available: needs a call
        self.client.force_login(boss)
        r = self.client.get(reverse("netdash:requests"))
        self.assertContains(r, req.reference)
        self.assertContains(r, "call the customer")
        r = self.client.get(reverse("netdash:request", args=[req.public_id]))
        self.assertContains(r, "Assign a technician")
        self.assertContains(r, "customer_phone=0712345678")
        self.client.post(reverse("netdash:request", args=[req.public_id]), {"action": "handled"})
        req.refresh_from_db()
        self.assertIsNotNone(req.office_handled_at)

    def test_badge_counts_unhandled(self):
        boss = user("boss2", Role.SUPER_ADMIN)
        self.new_request()
        self.client.force_login(boss)
        self.assertEqual(self.client.get(reverse("netdash:requests")).context["requests_waiting_count"], 1)
