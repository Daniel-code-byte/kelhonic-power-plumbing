"""Add the Find a Technician / payment sections to existing Privacy Policy and Terms pages.
Only inserts a section if it isn't already there; never removes or rewrites the owner's text."""
from django.db import migrations


def add_sections(apps, schema_editor):
    from apps.website.legal_content import PRIVACY, TERMS
    LegalPage = apps.get_model("website", "LegalPage")
    for kind, full, heading, before in (
        ("privacy", PRIVACY, "## Find a Technician and receipt checks", "## How we protect it"),
        ("terms", TERMS, "## Technicians and payments to Kelhonic", "## Client portal accounts"),
    ):
        page = LegalPage.objects.filter(kind=kind).first()
        if not page or heading in page.body:
            continue
        start = full.index(heading)
        section = full[start:full.index(before, start)]
        if before in page.body:
            page.body = page.body.replace(before, section + before, 1)
        else:
            page.body = page.body.rstrip() + "\n\n" + section.rstrip() + "\n"
        page.save()


class Migration(migrations.Migration):
    dependencies = [("website", "0012_about_swahili")]
    operations = [migrations.RunPython(add_sections, migrations.RunPython.noop)]
