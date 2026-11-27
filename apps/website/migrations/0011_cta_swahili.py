import importlib

from django.db import migrations


def fill(apps, schema_editor):
    importlib.import_module("apps.website.migrations.0010_swahili_defaults").fill(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [("website", "0010_swahili_defaults"), ("core", "0012_cta_swahili")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
