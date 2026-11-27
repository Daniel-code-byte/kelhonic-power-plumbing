from django.db import migrations

ROLES = [
    ("super_admin", "Super Admin", "Full system access, users, roles, settings and audit logs."),
    ("managing_director", "Managing Director", "Company performance, financial summaries, quotation approval, reports."),
    ("operations_manager", "Operations Manager", "Projects, assignments, progress, service requests and deadlines."),
    ("electrical", "Electrical Department", "Assigned electrical projects, progress, photos, work reports."),
    ("plumbing", "Plumbing Department", "Assigned plumbing projects, progress, photos, work reports."),
    ("sales", "Sales & Business Development", "Enquiries, leads, clients, quotations and follow-ups."),
    ("finance", "Finance & Accounts", "Invoices, payments, expenses, balances and financial reports."),
    ("hr", "HR & Administration", "Employee records, recruitment, assignments and staff documents."),
]


def seed(apps, schema_editor):
    Role = apps.get_model("accounts", "Role")
    for code, name, desc in ROLES:
        Role.objects.update_or_create(code=code, defaults={"name": name, "description": desc})


class Migration(migrations.Migration):
    dependencies = [("accounts", "0001_initial")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
