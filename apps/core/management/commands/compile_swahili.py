"""Build the Kiswahili translation files from locale/sw_catalogue.py.

    python manage.py compile_swahili          # write django.po + django.mo
    python manage.py compile_swahili --check  # list website text with no translation

Works without GNU gettext installed (uses polib)."""
import importlib.util
import re
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

PUBLIC_SKIP = ("dashboard", "admin", "emails", "portal", "registration", "pwa")
CALL = re.compile(r'''\b(?:_|gettext|gettext_lazy)\(\s*u?(?:"((?:[^"\\]|\\.)*)"|'((?:[^'\\]|\\.)*)')\s*\)''', re.S)
NCALL = re.compile(r'''\bngettext\(\s*u?'((?:[^'\\]|\\.)*)'\s*,\s*u?'((?:[^'\\]|\\.)*)'\s*,''', re.S)
IMPLICIT = re.compile(r'''gettext_lazy\(\s*((?:"(?:[^"\\]|\\.)*"\s*)+)\)''', re.S)
PY_SOURCES = ["apps/website/views.py", "apps/enquiries/views.py", "apps/enquiries/forms.py",
              "apps/website/forms.py", "apps/careers/forms.py", "apps/network/views.py",
              "apps/network/views_areas.py", "apps/network/areas.py"]


def _clean(s):
    return s.replace('\\"', '"').replace("\\'", "'")


def find_msgids(base: Path):
    """Every string marked for translation in the public templates and views."""
    from django.utils.translation.template import templatize
    found = {}

    def scan(src):
        for m in CALL.finditer(src):
            found.setdefault(_clean(m.group(1) if m.group(1) is not None else m.group(2)), None)
        for m in IMPLICIT.finditer(src):
            found.setdefault(_clean("".join(re.findall(r'"((?:[^"\\]|\\.)*)"', m.group(1)))), None)
        for m in NCALL.finditer(src):
            found[_clean(m.group(1))] = _clean(m.group(2))

    for path in sorted((base / "templates").rglob("*.html")):
        if path.relative_to(base / "templates").parts[0] in PUBLIC_SKIP:
            continue
        src = path.read_text(encoding="utf-8")
        if "trans" in src or "_(" in src:
            scan(templatize(src, origin=str(path)))
    for f in PY_SOURCES:
        p = base / f
        if p.exists():
            scan(p.read_text(encoding="utf-8"))
    return {k: v for k, v in found.items() if k.strip()}


class Command(BaseCommand):
    help = "Compile the Kiswahili website translations (locale/sw)."

    def add_arguments(self, parser):
        parser.add_argument("--check", action="store_true", help="Only report text that has no translation.")

    def handle(self, *args, check=False, **opts):
        import polib

        base = Path(settings.BASE_DIR)
        spec = importlib.util.spec_from_file_location("sw_catalogue", base / "locale" / "sw_catalogue.py")
        catalogue = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(catalogue)
        sw = catalogue.SW

        used = find_msgids(base)
        missing = [m for m in used if m not in sw]
        if check:
            for m in missing:
                self.stdout.write(f"  untranslated: {m}")
            self.stdout.write(f"{len(used)} strings in use, {len(missing)} without Kiswahili.")
            if missing:
                raise CommandError("Some website text has no Kiswahili translation.")
            return

        po = polib.POFile()
        po.metadata = {
            "Project-Id-Version": "Kelhonic Power & Plumbing website",
            "Language": "sw",
            "MIME-Version": "1.0",
            "Content-Type": "text/plain; charset=UTF-8",
            "Content-Transfer-Encoding": "8bit",
            "Plural-Forms": "nplurals=2; plural=(n != 1);",
        }
        for msgid, value in sw.items():
            plural = used.get(msgid)
            if isinstance(value, tuple):
                po.append(polib.POEntry(msgid=msgid, msgid_plural=plural or msgid,
                                        msgstr_plural={0: value[0], 1: value[1]}))
            else:
                po.append(polib.POEntry(msgid=msgid, msgstr=value))
        out = base / "locale" / "sw" / "LC_MESSAGES"
        out.mkdir(parents=True, exist_ok=True)
        po.save(str(out / "django.po"))
        po.save_as_mofile(str(out / "django.mo"))
        self.stdout.write(self.style.SUCCESS(f"Wrote {len(po)} Kiswahili strings to {out}."))
        if missing:
            self.stdout.write(self.style.WARNING(f"{len(missing)} strings still in English: run with --check to list them."))
