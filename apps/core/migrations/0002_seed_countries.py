"""
Reference data defined by the specification: Kenya/KES and Nigeria/NGN.
Tax rates are intentionally left at 0.00 — an authorised administrator must
configure them. Contact details are blank until official ones are supplied.
"""
from django.db import migrations


def seed(apps, schema_editor):
    Currency = apps.get_model("core", "CurrencyConfiguration")
    Country = apps.get_model("core", "CountryConfiguration")
    kes, _ = Currency.objects.get_or_create(code="KES", defaults={"name": "Kenya Shilling", "symbol": "KSh"})
    ngn, _ = Currency.objects.get_or_create(code="NGN", defaults={"name": "Nigerian Naira", "symbol": "₦"})
    Country.objects.get_or_create(
        code="KE",
        defaults={
            "name": "Kenya", "currency": kes, "region_label": "County",
            "office_label": "Kenya Headquarters", "display_order": 1,
        },
    )
    Country.objects.get_or_create(
        code="NG",
        defaults={
            "name": "Nigeria", "currency": ngn, "region_label": "State",
            "office_label": "Nigeria Office", "display_order": 2, "office_established": False,
        },
    )


class Migration(migrations.Migration):
    dependencies = [("core", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
