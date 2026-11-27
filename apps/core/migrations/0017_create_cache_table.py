"""Create the shared cache table when a database cache is configured (production default).

Does nothing when another cache (memory, Redis) is in use, so it is safe everywhere.
"""
from django.core.management import call_command
from django.db import migrations


def create_cache_table(apps, schema_editor):
    call_command("createcachetable", database=schema_editor.connection.alias, verbosity=0)


class Migration(migrations.Migration):
    dependencies = [("core", "0016_websitesetting_default_warranty_months")]
    operations = [migrations.RunPython(create_cache_table, migrations.RunPython.noop)]
