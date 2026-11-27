"""Technician arrival check-in and live 'on the way' tracking."""
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse
from django.utils import timezone

from apps.network import services
from apps.network.models import FieldJob

from .test_network import Base

# Maralal town centre is around 1.096 N, 36.698 E in the seed data; use the town's own coordinates.


class Arrival(Base):
    def job(self, **kw):
        return services.dispatch_job(professional=self.pro, user=self.ops, customer_name="Grace", customer_phone="0711222333",
                                     town=self.maralal, location_detail="Near Stabex", description="Lights out",
                                     service_type="electrical", scheduled_for=timezone.now() + timedelta(minutes=30), **kw)

    def test_permissions_policy_allows_own_site_location(self):
        r = self.client.get("/find/")
        self.assertIn("geolocation=(self)", r["Permissions-Policy"])

    def test_check_in_near_town_is_ok_and_far_is_flagged(self):
        t = (float(self.maralal.latitude), float(self.maralal.longitude))
        j = self.job()
        services.check_in(j, self.tech_user, t[0] + 0.01, t[1], 12)
        j.refresh_from_db()
        self.assertEqual(j.arrival_method, "gps")
        self.assertLess(j.arrival_distance_km, Decimal("2"))
        self.assertTrue(j.arrival_ok)
        j2 = self.job()
        services.check_in(j2, self.tech_user, t[0] + 0.5, t[1], 12)   # ~55 km away
        j2.refresh_from_db()
        self.assertFalse(j2.arrival_ok)
        from apps.security.fraud import scan
        self.assertIn("far_checkin", {f.rule for f in scan(notify=False)})

    def test_site_pin_tightens_the_check(self):
        t = (float(self.maralal.latitude), float(self.maralal.longitude))
        j = self.job()
        FieldJob.objects.filter(pk=j.pk).update(site_lat=Decimal(str(t[0])), site_lng=Decimal(str(t[1])))
        j.refresh_from_db()
        services.check_in(j, self.tech_user, t[0] + 0.03, t[1], 10)  # ~3.3 km: fine for a town, too far for a pin
        j.refresh_from_db()
        self.assertFalse(j.arrival_ok)

    def test_technician_flow_and_customer_live_view(self):
        t = (float(self.maralal.latitude), float(self.maralal.longitude))
        j = self.job()
        self.client.force_login(self.tech_user)
        page = reverse("netdash:field_job", args=[j.public_id])
        self.assertContains(self.client.get(page), "I'm on my way")
        self.client.post(page, {"action": "onmyway"})
        j.refresh_from_db()
        self.assertIsNotNone(j.en_route_at)
        self.assertContains(self.client.get(page), "data-live-share")
        r = self.client.post(reverse("netdash:field_job_location", args=[j.public_id]), {"lat": t[0] + 0.05, "lng": t[1], "acc": 20})
        self.assertEqual(r.json(), {"ok": True, "stop": False})
        # customer sees technician + ETA, rounded position
        card = services.job_card_url(j)
        token = card.rstrip("/").split("/")[-1]
        html = self.client.get(card).content.decode()
        self.assertIn("Your technician is on the way", html)
        live = self.client.get(reverse("network:job_card_live", args=[token])).json()
        self.assertTrue(live["live"])
        self.assertGreater(live["eta_min"], 1)
        self.assertEqual(live["tech"][0], round(t[0] + 0.05, 4))
        # arrival deletes the live point and stops sharing
        self.client.post(page, {"action": "arrive", "lat": t[0], "lng": t[1], "acc": 8})
        j.refresh_from_db()
        self.assertIsNotNone(j.arrived_at)
        self.assertIsNone(j.live_lat)
        r = self.client.post(reverse("netdash:field_job_location", args=[j.public_id]), {"lat": t[0], "lng": t[1]})
        self.assertTrue(r.json()["stop"])
        live = self.client.get(reverse("network:job_card_live", args=[token])).json()
        self.assertEqual((live["live"], live["arrived"]), (False, True))
        self.assertNotIn("tech", live)

    def test_other_technicians_cannot_post_location(self):
        j = self.job()
        services.on_my_way(j, self.tech_user)
        self.client.force_login(self.other_tech)
        r = self.client.post(reverse("netdash:field_job_location", args=[j.public_id]), {"lat": 1, "lng": 36})
        self.assertEqual(r.status_code, 403)

    def test_no_gps_check_in_is_recorded_and_start_work_checks_in(self):
        j = self.job()
        services.check_in(j, self.tech_user)
        j.refresh_from_db()
        self.assertEqual((j.arrival_method, j.arrival_ok), ("none", None))
        self.assertTrue(j.updates.filter(text__icontains="location unavailable").exists())

    def test_punctuality_uses_arrival(self):
        from apps.network import performance
        j = self.job()
        services.check_in(j, self.tech_user)
        FieldJob.objects.filter(pk=j.pk).update(arrived_at=j.scheduled_for + timedelta(hours=3), started_at=j.scheduled_for)
        s = performance.stats_for([self.pro])[self.pro.pk]
        self.assertEqual((s["scheduled"], s["on_time"]), (1, 0))
