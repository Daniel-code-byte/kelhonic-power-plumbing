"""Automatic optimisation of uploaded photos.

Every new upload to an ImageField in this project is: rotated upright (phone EXIF orientation),
shrunk to a sensible maximum size, stripped of metadata (GPS location etc.) and saved as WebP.
A typical 4 MB phone photo becomes ~150–300 KB, so pages load fast on mobile data.
"""
import io
import os

from django.core.files.base import ContentFile
from django.db.models import ImageField
from django.db.models.signals import pre_save

# Longest side in pixels per field name; anything else gets DEFAULT_MAX.
MAX_BY_FIELD = {
    "hero_image": 2400, "image": 2000, "cover_image": 2000, "intro_image": 2000, "about_image": 2000,
    "photo": 1200, "logo": 900, "logo_light": 900, "badge": 600,
}
DEFAULT_MAX = 1920
SKIP_FIELDS = {"favicon"}  # browsers need ico/png/svg here


def optimise(fieldfile, max_side):
    from PIL import Image, ImageOps
    fieldfile.open("rb")
    fieldfile.seek(0)
    img = Image.open(fieldfile)
    img = ImageOps.exif_transpose(img)
    has_alpha = img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info)
    img = img.convert("RGBA" if has_alpha else "RGB")
    img.thumbnail((max_side, max_side), Image.LANCZOS)
    out = io.BytesIO()
    img.save(out, "WEBP", quality=82, method=5)  # no exif/icc passed -> metadata stripped
    base = os.path.splitext(os.path.basename(fieldfile.name))[0]
    return ContentFile(out.getvalue(), name=f"{base}.webp")


def optimise_uploads(sender, instance, **kwargs):
    if not sender.__module__.startswith("apps."):
        return
    for field in sender._meta.fields:
        if not isinstance(field, ImageField) or field.name in SKIP_FIELDS:
            continue
        f = getattr(instance, field.attname)
        if not f or getattr(f, "_committed", True):
            continue  # nothing new uploaded
        try:
            new = optimise(f, MAX_BY_FIELD.get(field.name, DEFAULT_MAX))
        except Exception:
            continue  # keep the original if the image can't be processed
        f.save(new.name, new, save=False)


def connect():
    pre_save.connect(optimise_uploads, dispatch_uid="kp-optimise-uploads")
