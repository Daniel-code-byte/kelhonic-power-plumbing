"""Job cards, warranty claims, maintenance plans, tracking and technician performance."""
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Role
from apps.care import services as care
from apps.care.models import MaintenancePlan, PlanSubscription, WarrantyClaim
from apps.finance.services import record_payment
from apps.network import services
from apps.network.models import FieldJob, FieldJobItem, JobUpdate, Payout

from .test_network import PW, Base, user


class JobFlow(Base):
    def dispatched(self, **kw):
        return services.dispatch_job(professional=self.pro, user=self.ops, customer_name="Grace Nashipai",
                                     customer_phone="0711222333", customer_email="grace@example.com", town=self.maralal,
                                     location_detail="Near Stabex", description="Sockets dead", service_type="electrical", **kw)

    def run_to_completion(self):
        job = self.dispatched(scheduled_for=timezone.now() + timedelta(minutes=30))
        self.assertEqual(job.status, "assigned")
        services.submit_assessment(job, self.tech_user, assessment="Faulty breaker",
                                   items=[("Breaker", Decimal("1"), "pcs", Decimal("4000"))])
        inv = services.approve_job(job, self.ops, send_email=False)
        record_payment(invoice=inv, amount=inv.total, method="mpesa", user=self.finance, transaction_reference="CARD1")
        job.refresh_from_db()
        services.start_work(job, self.tech_user)
        services.complete_job(job, self.tech_user, "Breaker replaced")
        job.refresh_from_db()
        return job

    def test_job_card_customer_approves_signs_off_and_office_confirms(self):
        job = self.run_to_completion()
        url = services.job_card_url(job)
        h = self.client.get(url).content.decode()
        self.assertIn(job.reference, h)
        self.assertIn("Breaker", h)
        r = self.client.post(url, {"action": "signoff", "name": "Grace"})
        self.assertEqual(r.status_code, 302)
        job.refresh_from_db()
        self.assertIsNotNone(job.customer_signed_off_at)
        self.assertTrue(job.updates.filter(kind=JobUpdate.Kind.CUSTOMER).exists())
        payout = services.confirm_job(job, self.ops)
        self.assertEqual(payout.amount, Decimal("1200.00"))
        # bad or tampered token
        self.assertEqual(self.client.get(reverse("network:job_card", args=["nope"])).status_code, 404)

    def test_on_time_and_performance_pages(self):
        job = self.run_to_completion()
        services.confirm_job(job, self.ops)
        from apps.network import performance
        s = performance.stats_for([self.pro])[self.pro.pk]
        self.assertEqual((s["jobs"], s["done"], s["on_time_rate"], s["completion_rate"]), (1, 1, 100, 100))
        self.assertEqual(s["owed"], Decimal("1200.00"))
        self.client.force_login(self.ops)
        h = self.client.get(reverse("netdash:performance")).content.decode()
        self.assertIn("Amos Lekuton", h)
        self.assertEqual(self.client.get(reverse("netdash:performance_pro", args=[self.pro.public_id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("netdash:schedule")).status_code, 200)
        self.client.force_login(self.finance)
        r = self.client.get(reverse("netdash:commission_statement", args=[self.pro.public_id]))
        self.assertEqual(r.status_code, 200)
        body = r.content.decode()
        self.assertIn(job.reference, body)
        self.assertIn("1200.00", body)
        # technicians can't see other people's figures
        self.client.force_login(self.tech_user)
        self.assertEqual(self.client.get(reverse("netdash:performance")).status_code, 403)

    def test_warranty_claim_from_job_card_books_free_repair(self):
        job = self.run_to_completion()
        services.confirm_job(job, self.ops)
        job.refresh_from_db()
        self.assertTrue(job.under_warranty)
        url = services.job_card_url(job)
        self.client.post(url, {"action": "problem", "name": "Grace", "problem": "Breaker trips again"})
        claim = WarrantyClaim.objects.get()
        self.assertTrue(claim.within_warranty)
        # a second report adds to the open claim instead of a duplicate
        self.client.post(url, {"action": "problem", "name": "Grace", "problem": "Still tripping"})
        self.assertEqual(WarrantyClaim.objects.count(), 1)
        self.client.force_login(self.ops)
        self.assertContains(self.client.get(reverse("caredash:claims")), claim.reference)
        r = self.client.post(reverse("caredash:claim", args=[claim.public_id]), {"action": "approve", "professional": "", "note": ""})
        self.assertEqual(r.status_code, 302)
        claim.refresh_from_db()
        self.assertEqual(claim.status, "approved")
        self.assertEqual(claim.repair_job.status, "paid")
        self.assertEqual(claim.repair_job.repeat_of, job)
        self.assertTrue(claim.repair_job.can_start_work)
        self.assertEqual(self.client.get(reverse("caredash:claim", args=[claim.public_id])).status_code, 200)
        self.assertEqual(self.client.get(reverse("netdash:job", args=[job.public_id])).status_code, 200)

    def test_track_request_needs_matching_phone(self):
        job = self.dispatched()
        url = reverse("care:track")
        self.assertContains(self.client.get(url, {"reference": job.reference, "phone": "+254 711 222 333"}), "Open the job card")
        r = self.client.get(url, {"reference": job.reference, "phone": "0799999999"})
        self.assertContains(r, "couldn't find a request")
        self.assertNotContains(r, "Grace")


class Plans(Base):
    def setUp(self):
        super().setUp()
        self.plan = MaintenancePlan.objects.create(name="Home electrical check", trade="electrical", summary="Twice a year",
                                                   includes="Test sockets\nCheck earthing", visits_per_year=2, country=self.ke,
                                                   price_per_year=Decimal("6000"))

    def test_public_request_activate_invoice_and_visit(self):
        h = self.client.get(reverse("care:plans")).content.decode()
        self.assertIn("Home electrical check", h)
        self.assertIn("Check earthing", h)
        self.assertEqual(self.client.get("/sw/maintenance-plans/").status_code, 200)
        mail.outbox.clear()
        with self.captureOnCommitCallbacks(execute=True):
            r = self.client.post(reverse("care:plan", args=[self.plan.slug]), {
                "customer_name": "Peter Lenaimado", "phone": "0722333444", "email": "peter@example.com", "town": self.maralal.pk,
                "location_detail": "Lorroki Road", "consent": "on"})
        self.assertEqual(r.status_code, 302)
        sub = PlanSubscription.objects.get()
        self.assertEqual(sub.status, "requested")
        self.assertTrue(any(sub.reference in m.subject for m in mail.outbox))
        self.client.force_login(self.ops)
        self.assertContains(self.client.get(reverse("caredash:plans_admin")), sub.reference)
        start = timezone.localdate() + timedelta(days=2)
        r = self.client.post(reverse("caredash:subscription", args=[sub.public_id]),
                             {"action": "activate", "start_date": start.isoformat(), "professional": self.pro.pk, "bill": "on"})
        self.assertEqual(r.status_code, 302)
        sub.refresh_from_db()
        self.assertEqual(sub.status, "active")
        self.assertEqual(sub.invoice.status, "issued")
        self.assertEqual(sub.renews_on.year, start.year + 1)
        with self.assertRaises(Exception):  # visits wait for the plan invoice to be paid
            care.book_visit(sub, self.ops)
        record_payment(invoice=sub.invoice, amount=sub.invoice.total, method="mpesa", user=self.finance, transaction_reference="PLAN1")
        sub.refresh_from_db()
        job = care.book_visit(sub, self.ops)
        self.assertTrue(job.can_start_work)
        self.assertEqual(job.source, "plan")
        self.assertEqual(job.professional, self.pro)
        self.assertEqual(self.client.get(reverse("caredash:subscription", args=[sub.public_id])).status_code, 200)

    def test_sales_can_handle_care_but_not_edit_plans(self):
        sales = user("seller", Role.SALES)
        self.client.force_login(sales)
        self.assertEqual(self.client.get(reverse("caredash:claims")).status_code, 200)
        self.assertEqual(self.client.get(reverse("caredash:plan_new")).status_code, 403)
