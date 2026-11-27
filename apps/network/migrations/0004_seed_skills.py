"""Starter list of technician skills. Edit or add more in the admin; nothing is removed on re-run."""
from django.db import migrations

SKILLS = [
    ("House wiring and rewiring", "electrical"), ("Fault finding and repairs", "electrical"),
    ("Distribution boards and breakers", "electrical"), ("Sockets, switches and lighting", "electrical"),
    ("Security and outdoor lighting", "electrical"), ("Earthing and lightning protection", "electrical"),
    ("Solar installation", "electrical"), ("Inverters and battery backup", "electrical"),
    ("Generators and changeover switches", "electrical"), ("Electric showers and water heaters", "both"),
    ("Pipe installation and repairs", "plumbing"), ("Leak detection", "plumbing"),
    ("Taps, sinks and toilets", "plumbing"), ("Water tanks and booster pumps", "plumbing"),
    ("Borehole pumps", "plumbing"), ("Drain unblocking", "plumbing"),
    ("Septic tanks and sewer lines", "plumbing"), ("Gutters and rainwater harvesting", "plumbing"),
]


def seed(apps, schema_editor):
    Skill = apps.get_model("network", "Skill")
    for n, (name, trade) in enumerate(SKILLS):
        Skill.objects.get_or_create(name=name, defaults={"trade": trade, "order": n})


class Migration(migrations.Migration):
    dependencies = [("network", "0003_skill_fieldjob_assigned_by_and_more")]
    operations = [migrations.RunPython(seed, migrations.RunPython.noop)]
