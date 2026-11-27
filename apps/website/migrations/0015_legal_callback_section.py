"""Add the call-back section to an existing Privacy Policy. Never removes or rewrites the owner's text."""
from django.db import migrations


def add_section(apps, schema_editor):
    from apps.website.legal_content import PRIVACY
    LegalPage = apps.get_model("website", "LegalPage")
    heading, before = "## Call-back requests", "## Website chat assistant"
    page = LegalPage.objects.filter(kind="privacy").first()
    if not page or heading in page.body:
        return
    start = PRIVACY.index(heading)
    section = PRIVACY[start:PRIVACY.index(before, start)]
    for anchor in (before, "## How we protect it"):
        if anchor in page.body:
            page.body = page.body.replace(anchor, section + anchor, 1)
            break
    else:
        page.body = page.body.rstrip() + "\n\n" + section.rstrip() + "\n"
    page.save()


class Migration(migrations.Migration):
    dependencies = [("website", "0014_legal_chat_section")]
    operations = [migrations.RunPython(add_section, migrations.RunPython.noop)]
