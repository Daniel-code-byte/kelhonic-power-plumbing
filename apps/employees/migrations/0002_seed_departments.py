from django.db import migrations

DEPARTMENTS = [
    ("management", "Management"),
    ("operations", "Operations"),
    ("electrical", "Electrical"),
    ("plumbing", "Plumbing"),
    ("sales", "Sales & Business Development"),
    ("finance", "Finance & Accounts"),
    ("hr", "HR & Administration"),
]


def seed(apps, schema_editor):
    Department = apps.get_model("employees", "Department")
    for code, name in DEPARTMENTS:
        Department.objects.get_or_create(code=code, defaults={"name": name})


class Migration(migrations.Migration):
    dependencies = [("employees", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
