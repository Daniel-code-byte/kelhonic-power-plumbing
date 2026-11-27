"""Materials and stock: ledger integrity, receiving with average cost, jobs, counts, transfers, permissions."""
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.urls import reverse

from apps.network import services as net
from apps.stock import services
from apps.stock.models import JobMaterial, Material, PurchaseOrder, PurchaseOrderLine, StockMovement, Store, Supplier

from .test_network import Base


class Stock(Base):
    def setUp(self):
        super().setUp()
        self.nbi, _ = Store.objects.get_or_create(name="Nairobi store", defaults={"country": self.ke})
        self.mll, _ = Store.objects.get_or_create(name="Maralal store", defaults={"country": self.ke})
        self.sup = Supplier.objects.create(name="Kenwest Cables", email="orders@kenwest.example")
        self.cable = Material.objects.create(code="CBL-25", name="2.5mm twin cable", unit="m", currency=self.ke.currency,
                                             cost_price=Decimal("50"), sell_price=Decimal("80"), reorder_level=Decimal("20"),
                                             preferred_supplier=self.sup)

    def order(self, qty="100", cost="60"):
        po = PurchaseOrder.objects.create(supplier=self.sup, store=self.mll, currency=self.ke.currency, created_by=self.ops)
        PurchaseOrderLine.objects.create(order=po, material=self.cable, quantity=Decimal(qty), unit_cost=Decimal(cost))
        return po

    def test_receive_partial_then_full_with_average_cost(self):
        services.move(self.cable, self.mll, Decimal("100"), "opening", self.ops)  # 100 @ 50
        po = self.order("100", "60")
        services.send_order(po, self.ops)
        line = po.lines.get()
        services.receive(po, {line.pk: Decimal("40")}, self.ops)
        po.refresh_from_db(); self.cable.refresh_from_db()
        self.assertEqual(po.status, "partial")
        self.assertEqual(self.cable.cost_price, Decimal("52.86"))          # (100*50 + 40*60) / 140
        with self.assertRaises(ValidationError):
            services.receive(po, {line.pk: Decimal("61")}, self.ops)          # more than outstanding
        services.receive(po, {line.pk: Decimal("60")}, self.ops)
        po.refresh_from_db()
        self.assertEqual(po.status, "received")
        self.assertEqual(services.level(self.cable, self.mll), Decimal("200"))
        last = StockMovement.objects.filter(material=self.cable).first()
        self.assertEqual(last.balance_after, Decimal("200"))

    def test_job_issue_return_and_no_negative_stock(self):
        services.move(self.cable, self.mll, Decimal("30"), "opening", self.ops)
        job = net.dispatch_job(professional=self.pro, user=self.ops, customer_name="Grace", customer_phone="0711222333",
                               town=self.maralal, location_detail="x", description="Rewire", service_type="electrical")
        with self.assertRaises(ValidationError):
            services.issue_to_job(job, self.cable, self.mll, Decimal("31"), self.ops)
        use = services.issue_to_job(job, self.cable, self.mll, Decimal("25"), self.ops)
        self.assertEqual(services.level(self.cable, self.mll), Decimal("5"))
        self.assertIn(self.cable.pk, services.low_stock().values_list("material_id", flat=True))
        services.return_from_job(use, Decimal("5"), self.ops)
        use.refresh_from_db()
        self.assertEqual((use.used, services.level(self.cable, self.mll)), (Decimal("20"), Decimal("10")))
        s = services.job_materials_summary(job)
        self.assertEqual((s["cost"], s["price"]), (Decimal("1000.00"), Decimal("1600.00")))

    def test_technician_records_materials_on_own_job_only(self):
        services.move(self.cable, self.mll, Decimal("50"), "opening", self.ops)
        job = net.dispatch_job(professional=self.pro, user=self.ops, customer_name="Grace", customer_phone="0711222333",
                               town=self.maralal, location_detail="x", description="Rewire", service_type="electrical")
        url = reverse("stock:job_materials", args=[job.public_id])
        self.client.force_login(self.other_tech)
        self.assertEqual(self.client.post(url, {"material": self.cable.pk, "store": self.mll.pk, "quantity": "2"}).status_code, 403)
        self.client.force_login(self.tech_user)
        self.client.post(url, {"material": self.cable.pk, "store": self.mll.pk, "quantity": "2"})
        self.assertEqual(JobMaterial.objects.get().quantity, Decimal("2"))

    def test_count_and_transfer(self):
        services.move(self.cable, self.nbi, Decimal("50"), "opening", self.ops)
        with self.assertRaises(ValidationError):
            services.adjust(self.cable, self.nbi, Decimal("48"), "", self.ops)
        services.adjust(self.cable, self.nbi, Decimal("48"), "Monthly count", self.ops)
        services.transfer(self.cable, self.nbi, self.mll, Decimal("18"), self.ops)
        self.assertEqual((services.level(self.cable, self.nbi), services.level(self.cable, self.mll)), (Decimal("30"), Decimal("18")))
        with self.assertRaises(ValidationError):
            services.transfer(self.cable, self.nbi, self.mll, Decimal("31"), self.ops)

    def test_screens_and_permissions(self):
        services.move(self.cable, self.mll, Decimal("10"), "opening", self.ops)
        self.client.force_login(self.ops)
        h = self.client.get(reverse("stock:list")).content.decode()
        self.assertIn("2.5mm twin cable", h)
        self.assertIn("Low", h)
        r = self.client.post(reverse("stock:order_new"), {
            "supplier": self.sup.pk, "store": self.mll.pk, "currency": self.ke.currency.pk, "notes": "",
            "lines-TOTAL_FORMS": "3", "lines-INITIAL_FORMS": "0", "lines-MIN_NUM_FORMS": "1", "lines-MAX_NUM_FORMS": "1000",
            "lines-0-material": self.cable.pk, "lines-0-quantity": "50", "lines-0-unit_cost": "55",
            "lines-1-material": "", "lines-1-quantity": "", "lines-1-unit_cost": "0",
            "lines-2-material": "", "lines-2-quantity": "", "lines-2-unit_cost": "0"})
        self.assertEqual(r.status_code, 302)
        po = PurchaseOrder.objects.get()
        self.client.post(reverse("stock:order", args=[po.public_id]), {"action": "send"})
        self.client.post(reverse("stock:order", args=[po.public_id]), {"action": "receive", f"rcv-{po.lines.get().pk}": "50"})
        po.refresh_from_db()
        self.assertEqual(po.status, "received")
        self.assertEqual(self.client.get(reverse("stock:material", args=[self.cable.public_id])).status_code, 200)
        self.client.force_login(self.finance)
        self.assertEqual(self.client.get(reverse("stock:list")).status_code, 200)
        self.assertEqual(self.client.get(reverse("stock:material_new")).status_code, 403)
        self.client.force_login(self.tech_user)
        self.assertEqual(self.client.get(reverse("stock:list")).status_code, 403)
