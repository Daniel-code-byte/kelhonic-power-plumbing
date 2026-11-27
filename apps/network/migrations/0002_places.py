from django.db import migrations


def seed(apps, schema_editor):
    from apps.network.places import load
    load(apps)


class Migration(migrations.Migration):
    dependencies = [("network", "0001_initial"), ("core", "0002_seed_countries")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
