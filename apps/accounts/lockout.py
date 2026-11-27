"""
Login attempt protection.

Failures are counted per username AND per IP address. After
LOGIN_MAX_ATTEMPTS failures within LOGIN_LOCKOUT_SECONDS, further attempts
are refused until the window expires — even with the correct password.
"""
from django.conf import settings
from django.core.cache import cache

from apps.core.utils import get_client_ip


def _limits():
    return getattr(settings, "LOGIN_MAX_ATTEMPTS", 5), getattr(settings, "LOGIN_LOCKOUT_SECONDS", 900)


def _keys(request, username):
    return [f"login-fail:user:{(username or '').strip().lower()}", f"login-fail:ip:{get_client_ip(request)}"]


def is_locked(request, username):
    max_attempts, _ = _limits()
    ip_limit = max_attempts * 4  # an office NAT may share one IP
    user_key, ip_key = _keys(request, username)
    return (cache.get(user_key, 0) >= max_attempts) or (cache.get(ip_key, 0) >= ip_limit)


def register_failure(request, username):
    """Increment counters. Returns True if this failure triggered a lockout."""
    max_attempts, window = _limits()
    user_key, ip_key = _keys(request, username)
    for key in (user_key, ip_key):
        if not cache.add(key, 1, window):
            try:
                cache.incr(key)
            except ValueError:
                cache.set(key, 1, window)
    return cache.get(user_key, 0) == max_attempts


def reset(request, username):
    cache.delete(_keys(request, username)[0])
