"""Add the chat assistant section to an existing Privacy Policy. Never removes or rewrites the owner's text."""
from django.db import migrations


def add_section(apps, schema_editor):
    from apps.website.legal_content import PRIVACY
    LegalPage = apps.get_model("website", "LegalPage")
    heading, before = "## Website chat assistant", "## How we protect it"
    page = LegalPage.objects.filter(kind="privacy").first()
    if not page or heading in page.body:
        return
    start = PRIVACY.index(heading)
    section = PRIVACY[start:PRIVACY.index(before, start)]
    if before in page.body:
        page.body = page.body.replace(before, section + before, 1)
    else:
        page.body = page.body.rstrip() + "\n\n" + section.rstrip() + "\n"
    page.save()


class Migration(migrations.Migration):
    dependencies = [("website", "0013_legal_network_sections")]
    operations = [migrations.RunPython(add_section, migrations.RunPython.noop)]
