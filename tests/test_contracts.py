"""Commercial maintenance contracts: activation, billing (incl. pro-rated last period), visits, call-outs and SLA, payouts."""
from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse
from django.utils import timezone

from apps.care import contracts as svc
from apps.care.models import ContractSite, ServiceContract
from apps.network import services as net
from apps.network.models import FieldJob

from .test_network import Base


class Contracts(Base):
    def setUp(self):
        super().setUp()
        from apps.clients.models import Client
        self.client_org = Client.objects.create(name="Bursar", organisation="Lorroki Girls Secondary", email="bursar@example.com",
                                                phone="0722000111", country=self.ke)
        today = timezone.localdate()
        self.c = ServiceContract.objects.create(
            client=self.client_org, name="Lorroki Girls electrical maintenance", scope="Monthly board checks\nLighting repairs",
            start_date=today, end_date=today + timedelta(days=75), billing="1", amount_per_period=Decimal("30000"),
            visits_per_year=12, response_hours=4, default_professional=self.pro, created_by=self.ops)
        self.site = ContractSite.objects.create(contract=self.c, name="Main campus", town=self.maralal, address="Lorroki road")

    def test_activation_requires_sites_and_books_and_bills(self):
        empty = ServiceContract.objects.create(client=self.client_org, name="x", scope="x", start_date=self.c.start_date,
                                               end_date=self.c.end_date, amount_per_period=Decimal("1"))
        with self.assertRaises(ValidationError):
            svc.activate(empty)
        svc.activate(self.c, self.ops)
        result = svc.run_daily()
        self.assertEqual((result["billed"], result["visits"]), (1, 1))
        self.c.refresh_from_db()
        run = self.c.billing_runs.get()
        self.assertEqual(run.invoice.subtotal, Decimal("30000.00"))
        self.assertEqual(run.invoice.status, "issued")
        visit = FieldJob.objects.get(source="contract")
        self.assertEqual((visit.status, visit.contract_site, visit.allow_work_before_payment), ("approved", self.site, True))
        self.site.refresh_from_db()
        self.assertGreater(self.site.next_visit_on, timezone.localdate())
        self.assertEqual(svc.run_daily()["visits"], 0)  # not double-booked

    def test_last_period_is_pro_rated(self):
        svc.activate(self.c, self.ops)
        today = timezone.localdate()
        inv1 = svc.bill(self.c, today=today)
        inv2 = svc.bill(self.c, today=today)
        inv3 = svc.bill(self.c, today=today)
        self.c.refresh_from_db()
        self.assertIsNone(self.c.next_bill_on)
        self.assertLess(inv3.subtotal, Decimal("30000.00"))
        with self.assertRaises(ValidationError):
            svc.bill(self.c, today=today)

    def test_callout_sla_and_payout(self):
        svc.activate(self.c, self.ops)
        job = svc.log_callout(self.site, "No power in the lab block", self.ops)
        self.assertEqual(job.source, "callout")
        self.assertAlmostEqual((job.response_due_at - job.created_at).total_seconds(), 4 * 3600, delta=5)
        net.check_in(job, self.tech_user)
        job.refresh_from_db()
        self.assertTrue(job.sla_met)
        net.start_work(job, self.tech_user)
        net.complete_job(job, self.tech_user, "Replaced breaker")
        job.refresh_from_db()
        payout = net.confirm_job(job, self.ops)
        # 30,000/month = 360,000/yr over 12 visits on 1 site → 30,000 a visit; 30% → 9,000
        self.assertEqual((payout.amount, payout.currency), (Decimal("9000.00"), self.ke.currency))
        stats = svc.sla_stats(self.c)
        self.assertEqual((stats["callouts"], stats["rate"]), (1, 100))

    def test_late_callout_counts_against_sla(self):
        svc.activate(self.c, self.ops)
        job = svc.log_callout(self.site, "Burst pipe", self.ops)
        net.check_in(job, self.tech_user)
        FieldJob.objects.filter(pk=job.pk).update(arrived_at=job.response_due_at + timedelta(minutes=30))
        self.assertEqual(svc.sla_stats(self.c)["rate"], 0)

    def test_screens(self):
        self.client.force_login(self.ops)
        r = self.client.post(reverse("contracts:new"), {
            "client": self.client_org.pk, "name": "Estate plumbing", "trade": "plumbing", "scope": "Pumps\nTanks",
            "start_date": timezone.localdate().isoformat(), "end_date": (timezone.localdate() + timedelta(days=365)).isoformat(),
            "billing": "3", "amount_per_period": "90000", "payment_days": "30", "visits_per_year": "4", "response_hours": "24",
            "default_professional": self.pro.pk, "account_manager": "", "notes": "",
            "sites-TOTAL_FORMS": "2", "sites-INITIAL_FORMS": "0", "sites-MIN_NUM_FORMS": "0", "sites-MAX_NUM_FORMS": "1000",
            "sites-0-name": "Block A", "sites-0-town": self.maralal.pk, "sites-0-address": "Gate 1", "sites-0-is_active": "on",
            "sites-1-name": "", "sites-1-town": "", "sites-1-address": "", "sites-1-is_active": "on"})
        self.assertEqual(r.status_code, 302)
        c = ServiceContract.objects.get(name="Estate plumbing")
        self.assertEqual(c.sites.count(), 1)
        self.client.post(reverse("contracts:detail", args=[c.public_id]), {"action": "activate"})
        c.refresh_from_db()
        self.assertEqual(c.status, "active")
        self.client.post(reverse("contracts:detail", args=[c.public_id]), {"action": "callout", "co-site": c.sites.get().pk,
                                                                             "co-problem": "Pump not running"})
        self.assertTrue(FieldJob.objects.filter(source="callout", contract_site__contract=c).exists())
        self.assertContains(self.client.get(reverse("contracts:detail", args=[c.public_id])), "Call-out")
        self.assertEqual(self.client.get(reverse("contracts:list")).status_code, 200)
        self.client.force_login(self.tech_user)
        self.assertEqual(self.client.get(reverse("contracts:list")).status_code, 403)
