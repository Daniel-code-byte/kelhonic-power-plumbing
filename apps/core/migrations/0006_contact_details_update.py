"""
Contact details update supplied by the company (21 Nov 2026):
- WhatsApp: 0768 294 036 (replaces the earlier 0768 294 026 entry used for WhatsApp)
- Second Kenya number: +254 704 639 942
- Nigeria: +234 805 793 4964, email info@getkelhonic.com

Earlier values are only replaced if they still hold what the previous migration set,
so anything an administrator has since edited is left alone.
"""
from django.db import migrations

OLD_WHATSAPP = "254768294026"
WHATSAPP = "254768294036"
KE_SECOND = "+254 704 639 942"
NG_PHONE = "+234 805 793 4964"
EMAIL = "info@getkelhonic.com"


def apply(apps, schema_editor):
    WebsiteSetting = apps.get_model("core", "WebsiteSetting")
    Country = apps.get_model("core", "CountryConfiguration")

    site = WebsiteSetting.objects.filter(pk=1).first()
    if site:
        if site.whatsapp_number in ("", OLD_WHATSAPP):
            site.whatsapp_number = WHATSAPP
        if not site.secondary_phone:
            site.secondary_phone = KE_SECOND
        site.save()

    ke = Country.objects.filter(code="KE").first()
    if ke:
        if ke.whatsapp in ("", OLD_WHATSAPP):
            ke.whatsapp = WHATSAPP
        if not ke.phone_secondary:
            ke.phone_secondary = KE_SECOND
        ke.save()

    ng = Country.objects.filter(code="NG").first()
    if ng:
        if not ng.phone:
            ng.phone = NG_PHONE
        if not ng.email:
            ng.email = EMAIL
        if not ng.office_label or ng.office_label == "Nigeria Office":
            ng.office_label = "Nigeria"
        ng.save()


class Migration(migrations.Migration):
    dependencies = [("core", "0005_countryconfiguration_phone_secondary_and_more")]
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
