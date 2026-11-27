"""Server side of the technician offline queue.

When a technician has no signal, their phone saves the form (arrive, start, update, complete) and sends it
later. Each saved action carries:
  offline_id   a random ID, so an action sent twice (e.g. signal dropped mid-send) is only recorded once
  client_time  when it really happened, so arrival and on-time figures stay truthful
Replays from the phone send the header X-KP-Replay: 1 and get a JSON answer instead of a page.
"""
from datetime import timedelta

from django.contrib import messages
from django.core.cache import cache
from django.http import JsonResponse
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.dateparse import parse_datetime

MAX_AGE = timedelta(hours=72)        # older saved actions use the time they arrive
LIVE_WINDOW = timedelta(minutes=2)   # anything this recent is treated as live


def is_replay(request):
    return request.headers.get("X-KP-Replay") == "1"


def offline_id(request):
    value = (request.POST.get("offline_id") or "").strip()
    return value[:64] if value and all(c.isalnum() or c == "-" for c in value) else ""


def _key(request, oid):
    return f"kp-offline:{request.user.pk}:{oid}"


def already_done(request):
    oid = offline_id(request)
    return cache.get(_key(request, oid)) if oid else None


def remember(request, result):
    oid = offline_id(request)
    if oid:
        cache.set(_key(request, oid), result, 60 * 60 * 24 * 7)


def client_time(request, job):
    """The real time of a saved action, or None to use 'now'. Never in the future, never before the job existed."""
    raw = request.POST.get("client_time") or ""
    at = parse_datetime(raw) if raw else None
    if at is None:
        return None
    if timezone.is_naive(at):
        at = timezone.make_aware(at, timezone.utc)
    now = timezone.now()
    if at > now + LIVE_WINDOW or at < now - MAX_AGE or at < job.created_at:
        return None
    if now - at <= LIVE_WINDOW:
        return None
    return at


def done(request, job, message):
    result = {"ok": True, "message": message}
    remember(request, result)
    if is_replay(request):
        return JsonResponse(result)
    messages.success(request, message)
    return redirect("netdash:field_job", public_id=job.public_id)


def failed(request, error):
    """A saved action the server can't accept (e.g. the job was closed meanwhile). Not retried."""
    result = {"ok": False, "error": error}
    remember(request, result)
    return JsonResponse(result, status=409)


def offline_cacheable(view):
    """Allow the service worker to keep a copy of this page on the technician's phone for use without signal.

    Only pages marked with X-KP-Offline-Cache are ever stored; the copy is deleted when they sign out.
    """
    from functools import wraps

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        response = view(request, *args, **kwargs)
        if request.method == "GET" and response.status_code == 200 and "html" in response.get("Content-Type", ""):
            response["X-KP-Offline-Cache"] = "1"
            response["Cache-Control"] = "private, no-cache"
        return response
    return wrapper
