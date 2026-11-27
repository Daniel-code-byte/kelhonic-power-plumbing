"""
Official contact details supplied by the company (21 Nov 2026).
Only fills fields that are still blank, so later edits in the dashboard are never overwritten.
"""
from django.db import migrations

PHONE_DISPLAY = "0768 294 026"
PHONE_INTL = "+254 768 294 026"
WHATSAPP = "254768294026"
INFO_EMAIL = "info@getkelhonic.com"
SUPPORT_EMAIL = "support@getkelhonic.com"


def apply(apps, schema_editor):
    WebsiteSetting = apps.get_model("core", "WebsiteSetting")
    Country = apps.get_model("core", "CountryConfiguration")
    site, _ = WebsiteSetting.objects.get_or_create(pk=1)
    defaults = {
        "primary_phone": PHONE_INTL,
        "whatsapp_number": WHATSAPP,
        "primary_email": INFO_EMAIL,
        "support_email": SUPPORT_EMAIL,
        "notification_emails": INFO_EMAIL,
    }
    for field, value in defaults.items():
        if not getattr(site, field):
            setattr(site, field, value)
    site.save()

    ke = Country.objects.filter(code="KE").first()
    if ke:
        if not ke.phone:
            ke.phone = PHONE_DISPLAY
        if not ke.email:
            ke.email = INFO_EMAIL
        if not ke.whatsapp:
            ke.whatsapp = WHATSAPP
        ke.save()


class Migration(migrations.Migration):
    dependencies = [("core", "0003_websitesetting_support_email_and_more")]
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
