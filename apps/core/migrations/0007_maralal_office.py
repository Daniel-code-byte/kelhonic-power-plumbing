from django.db import migrations

ADDRESS = "Maralal, Samburu County\nNear Stabex petrol station, opposite Tower Sacco"
MAP = "https://maps.google.com/maps?q=Stabex%20petrol%20station%2C%20Maralal%2C%20Kenya&z=16&output=embed"


def set_office(apps, schema_editor):
    Country = apps.get_model("core", "CountryConfiguration")
    Country.objects.filter(code="KE").update(
        office_label="Head office, Maralal", office_established=True, address=ADDRESS, map_embed_url=MAP)


class Migration(migrations.Migration):
    dependencies = [("core", "0006_contact_details_update")]
    operations = [migrations.RunPython(set_office, migrations.RunPython.noop)]
