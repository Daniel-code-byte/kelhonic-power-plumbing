from django.db import migrations


def stores(apps, schema_editor):
    Office = apps.get_model("core", "Office")
    Store = apps.get_model("stock", "Store")
    for o in Office.objects.all():
        Store.objects.get_or_create(name=f"{o.town} store", defaults={"office": o, "country_id": o.country_id})


class Migration(migrations.Migration):
    dependencies = [("stock", "0001_initial"), ("core", "0016_websitesetting_default_warranty_months")]
    operations = [migrations.RunPython(stores, migrations.RunPython.noop)]
