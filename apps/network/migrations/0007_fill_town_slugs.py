from django.db import migrations


def fill(apps, schema_editor):
    from apps.network.models import unique_town_slug
    Town = apps.get_model("network", "Town")
    for t in Town.objects.select_related("region").order_by("is_neighbourhood", "pk"):
        if not t.slug:
            t.slug = unique_town_slug(Town, t.name, t.region.name, t.pk)
            t.save(update_fields=["slug"])


class Migration(migrations.Migration):
    dependencies = [("network", "0006_town_slug")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
