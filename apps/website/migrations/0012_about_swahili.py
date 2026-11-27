import importlib

from django.db import migrations


def fill(apps, schema_editor):
    importlib.import_module("apps.website.migrations.0010_swahili_defaults").fill(apps, schema_editor)


class Migration(migrations.Migration):
    dependencies = [("website", "0011_cta_swahili"), ("core", "0013_about_swahili")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
