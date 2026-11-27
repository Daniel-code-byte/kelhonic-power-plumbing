"""
KRA eTIMS (Online Sales Control Unit) integration records.

Kenyan invoices are sent to KRA when they are issued; credit notes are sent
when an eTIMS-reported invoice is cancelled or refunded. Every attempt is kept
with KRA's response so the tax record can always be traced.
"""
from django.conf import settings
from django.db import models


class EtimsConfig(models.Model):
    class Env(models.TextChoices):
        SANDBOX = "sandbox", "Sandbox (testing with KRA)"
        PRODUCTION = "production", "Production (live tax invoices)"

    enabled = models.BooleanField(default=False, help_text="Send issued Kenyan invoices to KRA eTIMS")
    environment = models.CharField(max_length=12, choices=Env.choices, default=Env.SANDBOX)
    kra_pin = models.CharField("KRA PIN", max_length=11, blank=True)
    branch_id = models.CharField(max_length=2, default="00", help_text="00 is the head office")
    device_serial = models.CharField(max_length=100, blank=True, help_text="Issued by KRA when the OSCU was approved")
    cmc_key_encrypted = models.TextField(blank=True, editable=False)
    sdc_id = models.CharField("CU / SDC ID", max_length=40, blank=True, editable=False)
    mrc_no = models.CharField(max_length=40, blank=True, editable=False)
    initialized_at = models.DateTimeField(null=True, blank=True, editable=False)
    next_invoice_no = models.PositiveIntegerField(default=1, editable=False,
                                                  help_text="eTIMS invoice numbers run in sequence per device")
    codes_fetched_at = models.DateTimeField(null=True, blank=True, editable=False)
    default_item_class = models.CharField(max_length=20, blank=True, help_text="KRA item classification used when a line has no mapping")
    zero_rate_tax_type = models.CharField(max_length=1, default="A", help_text="A = exempt, C = zero-rated: used for 0% invoices")
    unpaid_payment_type = models.CharField(max_length=2, default="02", help_text="Payment type code for invoices issued on credit")
    credit_note_reason = models.CharField(max_length=2, default="06", help_text="Refund reason code used on credit notes")
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "eTIMS settings"

    def __str__(self):
        return "eTIMS settings"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    @property
    def base_url(self):
        return getattr(settings, "ETIMS_URLS", {}).get(self.environment) or {
            "sandbox": "https://etims-api-sbx.kra.go.ke/etims-api",
            "production": "https://etims-api.kra.go.ke/etims-api",
        }[self.environment]

    @property
    def is_ready(self):
        return self.enabled and bool(self.kra_pin and self.device_serial and self.cmc_key_encrypted)

    def get_cmc_key(self):
        if not self.cmc_key_encrypted:
            return ""
        from apps.security.totp import decrypt
        return decrypt(self.cmc_key_encrypted)

    def set_cmc_key(self, key):
        from apps.security.totp import encrypt
        self.cmc_key_encrypted = encrypt(key) if key else ""


class EtimsCode(models.Model):
    """Code tables downloaded from KRA (selectCodeList), e.g. payment types, units, refund reasons."""
    cd_cls = models.CharField(max_length=10, db_index=True)
    cd_cls_name = models.CharField(max_length=100, blank=True)
    cd = models.CharField(max_length=20)
    name = models.CharField(max_length=200)
    is_used = models.BooleanField(default=True)

    class Meta:
        unique_together = [("cd_cls", "cd")]
        ordering = ["cd_cls", "cd"]


class EtimsItemClass(models.Model):
    """KRA item classifications (selectItemClsList)."""
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=300)
    tax_type = models.CharField(max_length=1, blank=True)
    level = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["code"]

    def __str__(self):
        return f"{self.code} — {self.name}"


class EtimsItem(models.Model):
    """An item registered with KRA (saveItem). Invoice lines are reported under one of these."""
    class ProductType(models.TextChoices):
        RAW = "1", "Raw material"
        FINISHED = "2", "Finished product"
        SERVICE = "3", "Service"

    key = models.SlugField(max_length=40, unique=True, help_text="Internal name, e.g. electrical-services")
    name = models.CharField(max_length=200)
    keywords = models.CharField(max_length=300, blank=True, help_text="Comma-separated words that send an invoice line to this item")
    product_type = models.CharField(max_length=1, choices=ProductType.choices, default=ProductType.SERVICE)
    item_class = models.CharField("KRA item class", max_length=20, blank=True)
    pkg_unit = models.CharField(max_length=5, default="NT")
    qty_unit = models.CharField(max_length=5, default="U")
    item_code = models.CharField(max_length=20, blank=True, help_text="Assigned when registered, e.g. KE3NTU0000001")
    registered_at = models.DateTimeField(null=True, blank=True)
    is_default = models.BooleanField(default=False)
    order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["order", "name"]

    def __str__(self):
        return self.name


class EtimsSubmission(models.Model):
    class Kind(models.TextChoices):
        SALE = "sale", "Tax invoice"
        CREDIT = "credit", "Credit note"

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting to send"
        SENT = "sent", "Accepted by KRA"
        FAILED = "failed", "Rejected by KRA"

    invoice = models.ForeignKey("invoices.Invoice", on_delete=models.PROTECT, related_name="etims_submissions")
    refund = models.ForeignKey("finance.Refund", on_delete=models.PROTECT, null=True, blank=True, related_name="etims_submissions")
    kind = models.CharField(max_length=6, choices=Kind.choices, default=Kind.SALE)
    amount = models.DecimalField(max_digits=16, decimal_places=2, default=0)
    invc_no = models.PositiveIntegerField(null=True, blank=True, help_text="Sequential eTIMS invoice number")
    org_invc_no = models.PositiveIntegerField(null=True, blank=True, help_text="Original eTIMS invoice (credit notes)")
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING, db_index=True)
    attempts = models.PositiveSmallIntegerField(default=0)
    last_error = models.CharField(max_length=500, blank=True)
    result_code = models.CharField(max_length=10, blank=True)
    payload = models.JSONField(null=True, blank=True)
    response = models.JSONField(null=True, blank=True)
    rcpt_no = models.PositiveIntegerField(null=True, blank=True)
    tot_rcpt_no = models.PositiveIntegerField(null=True, blank=True)
    intrl_data = models.CharField(max_length=200, blank=True)
    rcpt_sign = models.CharField(max_length=200, blank=True)
    sdc_datetime = models.DateTimeField(null=True, blank=True)
    sdc_id = models.CharField(max_length=40, blank=True)
    mrc_no = models.CharField(max_length=40, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    sent_at = models.DateTimeField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["invoice"], condition=models.Q(kind="sale"), name="one_etims_sale_per_invoice"),
            models.UniqueConstraint(fields=["invc_no"], condition=models.Q(invc_no__isnull=False), name="unique_etims_invoice_no"),
        ]

    def __str__(self):
        return f"{self.get_kind_display()} {self.invc_no or '—'} for {self.invoice.number}"

    @property
    def cu_invoice_no(self):
        return f"{self.sdc_id}/{self.rcpt_no}" if self.sdc_id and self.rcpt_no else ""

    @property
    def verify_url(self):
        if not self.rcpt_sign:
            return ""
        cfg = EtimsConfig.load()
        tpl = getattr(settings, "ETIMS_VERIFY_URL",
                      "https://etims.kra.go.ke/common/link/etims/receipt/indexEtimsReceiptData?Data={tin}{bhf}{sign}")
        return tpl.format(tin=cfg.kra_pin, bhf=cfg.branch_id, sign=self.rcpt_sign)
