from django.db import migrations

ITEMS = [
    ("electrical-services", "Electrical installation and repair services", "wiring,socket,breaker,lighting,electrical,earthing,board,fault", "3", True, 1),
    ("plumbing-services", "Plumbing and drainage services", "plumb,pipe,leak,drain,toilet,sink,tap,sewer,tank,water", "3", False, 2),
    ("solar-power-services", "Solar and backup power services", "solar,inverter,battery,generator,backup", "3", False, 3),
    ("maintenance-plan", "Maintenance plan (annual)", "maintenance plan,annual plan,check-up", "3", False, 4),
]


def seed(apps, schema_editor):
    Item = apps.get_model("etims", "EtimsItem")
    for key, name, kw, ptype, default, order in ITEMS:
        Item.objects.get_or_create(key=key, defaults={"name": name, "keywords": kw, "product_type": ptype,
                                                      "is_default": default, "order": order})


class Migration(migrations.Migration):
    dependencies = [("etims", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
