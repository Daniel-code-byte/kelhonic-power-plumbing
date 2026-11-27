"""Add the Cookie Policy and refresh untouched Privacy/Terms drafts with payment and portal wording."""
from django.db import migrations
from django.utils import timezone


def apply(apps, schema_editor):
    from apps.website.legal_content import COOKIES, PRIVACY, TERMS

    LegalPage = apps.get_model("website", "LegalPage")
    today = timezone.localdate()
    LegalPage.objects.get_or_create(kind="cookies", defaults={"title": "Cookie Policy", "body": COOKIES, "effective_date": today})
    for kind, title, body in [("privacy", "Privacy Policy", PRIVACY), ("terms", "Terms and Conditions", TERMS)]:
        page = LegalPage.objects.filter(kind=kind).first()
        if page is None:
            LegalPage.objects.create(kind=kind, title=title, body=body, effective_date=today)
        elif "[Administrator note: review this draft" in page.body:  # still the original, unedited draft
            page.body, page.effective_date = body, today
            page.save()


class Migration(migrations.Migration):
    dependencies = [("website", "0002_alter_legalpage_kind")]
    operations = [migrations.RunPython(apply, migrations.RunPython.noop)]
