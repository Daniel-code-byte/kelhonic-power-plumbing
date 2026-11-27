"""
Cookie-free visitor analytics, recorded on our own server.

No cookies, no IP addresses, no third parties. A visitor is a hash of
(IP, browser, date, secret) that changes every day, so the same person can't be
followed from one day to the next. Browsers that send Do Not Track or Global
Privacy Control are not recorded at all.
"""
from django.db import models


class PageView(models.Model):
    class Source(models.TextChoices):
        DIRECT = "direct", "Direct"
        SEARCH = "search", "Search engines"
        SOCIAL = "social", "Social media"
        REFERRAL = "referral", "Other websites"
        CAMPAIGN = "campaign", "Campaigns (utm)"
        INTERNAL = "internal", "Within the site"

    class Device(models.TextChoices):
        MOBILE = "mobile", "Phone"
        TABLET = "tablet", "Tablet"
        DESKTOP = "desktop", "Computer"

    day = models.DateField(db_index=True)
    hour = models.PositiveSmallIntegerField(default=0)
    path = models.CharField(max_length=200, db_index=True)
    lang = models.CharField(max_length=5, default="en")
    visitor = models.CharField(max_length=16, db_index=True)
    is_entry = models.BooleanField(default=False, help_text="First page this visitor saw today")
    source = models.CharField(max_length=10, choices=Source.choices, default=Source.DIRECT)
    referrer_host = models.CharField(max_length=100, blank=True)
    utm_source = models.CharField(max_length=60, blank=True)
    utm_campaign = models.CharField(max_length=60, blank=True)
    device = models.CharField(max_length=8, choices=Device.choices, default=Device.DESKTOP)

    class Meta:
        indexes = [models.Index(fields=["day", "visitor"])]


class Conversion(models.Model):
    class Kind(models.TextChoices):
        QUOTE = "quote", "Quote request"
        CALLBACK = "callback", "Call-back request"
        CONTACT = "contact", "Contact message"
        PLAN = "plan", "Maintenance plan request"
        CALL = "call", "Tapped call on a technician"
        WHATSAPP = "whatsapp", "Tapped WhatsApp on a technician"
        PAYMENT = "payment", "Online payment"

    day = models.DateField(db_index=True)
    kind = models.CharField(max_length=10, choices=Kind.choices, db_index=True)
    visitor = models.CharField(max_length=16, blank=True)
    path = models.CharField(max_length=200, blank=True, help_text="Page where it happened")
    entry_path = models.CharField(max_length=200, blank=True, help_text="Page the visitor arrived on today")
    source = models.CharField(max_length=10, blank=True)
    utm_campaign = models.CharField(max_length=60, blank=True)
