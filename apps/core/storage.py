"""
Private file storage for sensitive uploads (CVs, enquiry attachments).

Files land in PRIVATE_MEDIA_ROOT, which Nginx must NOT expose. They are
served only via permission-checked views in the dashboard.
"""
import os
import uuid

from django.conf import settings
from django.core.files.storage import FileSystemStorage
from django.utils.deconstruct import deconstructible
from django.utils.functional import LazyObject


class PrivateFileURLError(NotImplementedError):
    """Raised when code asks for a private file's URL. Templates fail silently on it."""

    silent_variable_failure = True


class _PrivateStorage(FileSystemStorage):
    def __init__(self):
        super().__init__(location=settings.PRIVATE_MEDIA_ROOT, base_url=None)

    def url(self, name):  # no public URL, ever
        raise PrivateFileURLError("Private files have no public URL.")


class PrivateStorageLazy(LazyObject):
    def _setup(self):
        self._wrapped = _PrivateStorage()


private_storage = PrivateStorageLazy()


def get_private_storage():
    return private_storage


@deconstructible
class RandomFilename:
    """Store uploads under a random name to prevent guessing / path tricks."""

    def __init__(self, prefix):
        self.prefix = prefix

    def __call__(self, instance, filename):
        ext = os.path.splitext(filename)[1].lower()[:10]
        return f"{self.prefix}/{uuid.uuid4().hex}{ext}"
