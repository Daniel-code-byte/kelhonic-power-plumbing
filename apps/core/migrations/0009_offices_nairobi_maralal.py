from django.db import migrations

MARALAL_MAP = "https://maps.google.com/maps?q=Stabex%20petrol%20station%2C%20Maralal%2C%20Kenya&z=16&output=embed"
NAIROBI_MAP = "https://maps.google.com/maps?q=Nairobi%2C%20Kenya&z=12&output=embed"


def create_offices(apps, schema_editor):
    Country = apps.get_model("core", "CountryConfiguration")
    Office = apps.get_model("core", "Office")
    ke = Country.objects.filter(code="KE").first()
    if not ke:
        return
    Office.objects.get_or_create(kind="hq", country=ke, defaults={
        "name": "Nairobi head office", "town": "Nairobi", "address": "Nairobi, Kenya",
        "phone": ke.phone, "phone_secondary": ke.phone_secondary, "email": ke.email,
        "map_embed_url": NAIROBI_MAP, "directions_query": "Nairobi, Kenya", "display_order": 0})
    Office.objects.get_or_create(name="Maralal branch", country=ke, defaults={
        "kind": "branch", "town": "Maralal",
        "address": "Maralal, Samburu County\nNear Stabex petrol station, opposite Tower Sacco",
        "phone": ke.phone, "phone_secondary": ke.phone_secondary, "email": ke.email,
        "map_embed_url": MARALAL_MAP, "directions_query": "Stabex petrol station Maralal Kenya", "display_order": 1})
    # The country record now only carries country-wide contacts; addresses live on offices.
    Country.objects.filter(code="KE").update(office_label="Kenya", address="", map_embed_url="", office_established=True)


class Migration(migrations.Migration):
    dependencies = [("core", "0008_office")]
    operations = [migrations.RunPython(create_offices, migrations.RunPython.noop)]
