"""Single entry point for writing audit records."""
import logging

from apps.core.utils import get_client_ip

from .models import AuditLog

logger = logging.getLogger(__name__)


def log_action(action, *, request=None, user=None, obj=None, details=None, username=""):
    """
    Record an audit event. Never raises: auditing must not break the action
    being audited (failures are logged to the application log instead).
    """
    try:
        if user is None and request is not None and getattr(request, "user", None) and request.user.is_authenticated:
            user = request.user
        entry = AuditLog(
            user=user if (user and user.pk) else None,
            username=(user.get_username() if user and user.pk else username)[:150],
            action=action,
            details=details or {},
        )
        if obj is not None:
            entry.object_type = obj._meta.label[:80]
            entry.object_id = str(obj.pk)[:64]
            entry.object_repr = str(obj)[:200]
        if request is not None:
            entry.ip_address = get_client_ip(request) or None
            entry.user_agent = request.META.get("HTTP_USER_AGENT", "")[:300]
        entry.save()
        return entry
    except Exception:  # noqa: BLE001
        logger.exception("Failed to write audit log for %s", action)
        return None
