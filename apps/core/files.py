"""Serve private files only after the caller has checked permission."""
import mimetypes
import os

from django.http import FileResponse, Http404

from apps.audit.models import AuditLog
from apps.audit.services import log_action


def serve_private_file(request, field_file, download_name="", obj=None):
    if not field_file:
        raise Http404("No file.")
    try:
        handle = field_file.open("rb")
    except (FileNotFoundError, OSError):
        raise Http404("File not found.")
    name = download_name or os.path.basename(field_file.name)
    content_type = mimetypes.guess_type(name)[0] or "application/octet-stream"
    log_action(AuditLog.Action.FILE_DOWNLOADED, request=request, obj=obj, details={"file": name})
    response = FileResponse(handle, as_attachment=True, filename=name, content_type=content_type)
    response["X-Content-Type-Options"] = "nosniff"
    response["Cache-Control"] = "private, no-store"
    return response
