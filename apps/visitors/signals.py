"""Turn the site's real outcomes into conversions."""
import logging

from django.db.models.signals import post_save
from django.dispatch import receiver

from .tracking import record_conversion

logger = logging.getLogger(__name__)


def _safe(kind):
    try:
        record_conversion(kind)
    except Exception:  # noqa: BLE001
        logger.exception("Could not record conversion")


@receiver(post_save, sender="enquiries.Enquiry")
def enquiry(sender, instance, created, **kw):
    if created and instance.source in ("website_quote", "chat"):
        _safe("quote")


@receiver(post_save, sender="callcenter.CallbackRequest")
def callback(sender, instance, created, **kw):
    if created and instance.source in ("website", "chat"):
        _safe("callback")


@receiver(post_save, sender="website.ContactMessage")
def contact(sender, instance, created, **kw):
    if created:
        _safe("contact")


@receiver(post_save, sender="care.PlanSubscription")
def plan(sender, instance, created, **kw):
    if created:
        _safe("plan")


@receiver(post_save, sender="network.ContactEvent")
def tech_contact(sender, instance, created, **kw):
    if created and instance.kind in ("call", "whatsapp"):
        _safe(instance.kind)


@receiver(post_save, sender="finance.PaystackTransaction")
def online_payment(sender, instance, created, **kw):
    if instance.status == "success" and not getattr(instance, "_kp_counted", False):
        instance._kp_counted = True
        from .models import Conversion
        if not Conversion.objects.filter(kind="payment", path=f"/pay/{instance.reference}"[:200]).exists():
            try:
                record_conversion("payment", path=f"/pay/{instance.reference}")
            except Exception:  # noqa: BLE001
                logger.exception("Could not record payment conversion")
