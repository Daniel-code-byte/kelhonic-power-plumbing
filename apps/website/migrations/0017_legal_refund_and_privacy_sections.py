"""Create the Refund Policy and add the Children, Outside services and Emails sections and the data request
link to an existing Privacy Policy. Only adds what is missing; never removes or rewrites the owner's text."""
from django.db import migrations


def _section(text, heading):
    start = text.index(heading)
    nxt = text.find("\n## ", start + 3)
    return text[start:nxt + 1 if nxt != -1 else len(text)].rstrip() + "\n\n"


def forwards(apps, schema_editor):
    from apps.website.legal_content import PRIVACY, REFUND
    LegalPage = apps.get_model("website", "LegalPage")
    LegalPage.objects.get_or_create(kind="refund", defaults={"title": "Refund Policy", "body": REFUND})

    page = LegalPage.objects.filter(kind="privacy").first()
    if not page:
        return
    body = page.body
    for heading in ("## Children", "## Outside services on our website", "## Emails from us"):
        if heading in body:
            continue
        section = _section(PRIVACY, heading)
        if "## How we protect it" in body:
            body = body.replace("## How we protect it", section + "## How we protect it", 1)
        else:
            body = body.rstrip() + "\n\n" + section.rstrip() + "\n"
    old = "To exercise these rights, email info@getkelhonic.com."
    if "/privacy/request/" not in body and old in body:
        start = PRIVACY.index("To exercise these rights")
        end = PRIVACY.index(" You may also complain", start)
        body = body.replace(old, PRIVACY[start:end], 1)
    if body != page.body:
        page.body = body
        page.save()


class Migration(migrations.Migration):
    dependencies = [("website", "0016_refund_policy")]
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
