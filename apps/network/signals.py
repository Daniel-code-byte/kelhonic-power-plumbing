from django.db.models.signals import post_save
from django.dispatch import receiver


@receiver(post_save, sender="invoices.Invoice")
def invoice_changed(sender, instance, **kwargs):
    from .services import sync_payment
    sync_payment(instance)


from django.db.models.signals import post_delete  # noqa: E402


@receiver([post_save, post_delete], sender="network.ServiceArea")
@receiver([post_save, post_delete], sender="network.Professional")
def refresh_town_coverage(sender, **kwargs):
    """Town pages appear or disappear as technicians and service areas change."""
    from . import areas
    areas.clear()
