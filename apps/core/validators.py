"""
Upload validation. Checks extension, size AND file signature (magic bytes)
so a renamed executable cannot be uploaded as a "PDF".
"""
import os

from django.conf import settings
from django.core.exceptions import ValidationError

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
DOCUMENT_EXTENSIONS = {".pdf", ".doc", ".docx"}
ATTACHMENT_EXTENSIONS = IMAGE_EXTENSIONS | {".pdf"}

_SIGNATURES = {
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".png": [b"\x89PNG\r\n\x1a\n"],
    ".webp": [b"RIFF"],
    ".pdf": [b"%PDF"],
    ".docx": [b"PK\x03\x04"],
    ".doc": [b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"],
}


def _read_head(f, n=16):
    pos = f.tell() if hasattr(f, "tell") else 0
    f.seek(0)
    head = f.read(n)
    f.seek(pos)
    return head


def _validate(f, allowed, max_size, label):
    if not f:
        return
    ext = os.path.splitext(f.name)[1].lower()
    if ext not in allowed:
        raise ValidationError(
            f"Unsupported {label} type. Allowed: {', '.join(sorted(e.lstrip('.') for e in allowed))}."
        )
    size = getattr(f, "size", None)
    if size is not None and size > max_size:
        raise ValidationError(f"File is too large. Maximum size is {max_size // (1024 * 1024)} MB.")
    if size == 0:
        raise ValidationError("The uploaded file is empty.")
    # Sniff fresh uploads: raw UploadedFile, or a model FieldFile that wraps an
    # uncommitted upload (what ModelForm validation passes in).
    is_fresh = hasattr(f, "content_type") or getattr(f, "_committed", True) is False
    if is_fresh:
        head = _read_head(f)
        sigs = _SIGNATURES.get(ext, [])
        if sigs and not any(head.startswith(s) for s in sigs):
            raise ValidationError("The file content does not match its extension.")
        if ext == ".webp" and head[8:12] != b"WEBP":
            raise ValidationError("The file content does not match its extension.")


def validate_image_upload(f):
    _validate(f, IMAGE_EXTENSIONS, settings.MAX_IMAGE_UPLOAD_SIZE, "image")


def validate_document_upload(f):
    _validate(f, DOCUMENT_EXTENSIONS, settings.MAX_DOCUMENT_UPLOAD_SIZE, "document")


def validate_attachment_upload(f):
    _validate(f, ATTACHMENT_EXTENSIONS, settings.MAX_DOCUMENT_UPLOAD_SIZE, "attachment")
