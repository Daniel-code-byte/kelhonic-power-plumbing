"""
Append-only audit trail of important administrative activity.
Rows are never edited or deleted through the application.
"""
from django.conf import settings
from django.db import models


class AuditLog(models.Model):
    class Action(models.TextChoices):
        LOGIN = "login", "User login"
        LOGIN_FAILED = "login_failed", "Failed login"
        LOGOUT = "logout", "User logout"
        LOCKOUT = "lockout", "Account locked (too many attempts)"
        PASSWORD_CHANGE = "password_change", "Password changed"
        PASSWORD_RESET = "password_reset", "Password reset requested"
        USER_CREATED = "user_created", "User created"
        USER_UPDATED = "user_updated", "User updated"
        ROLE_CHANGED = "role_changed", "Role changed"
        USER_DEACTIVATED = "user_deactivated", "User deactivated"
        USER_ACTIVATED = "user_activated", "User activated"
        CREATED = "created", "Record created"
        UPDATED = "updated", "Record updated"
        STATUS_CHANGED = "status_changed", "Status changed"
        APPROVED = "approved", "Approved"
        ARCHIVED = "archived", "Record archived"
        DELETED = "deleted", "Record deleted"
        CONTENT_CHANGED = "content_changed", "Content changed"
        PAYMENT_RECORDED = "payment_recorded", "Payment recorded"
        FILE_DOWNLOADED = "file_downloaded", "Private file downloaded"

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True, related_name="audit_logs"
    )
    username = models.CharField(max_length=150, blank=True, help_text="Kept even if the user is later removed")
    action = models.CharField(max_length=30, choices=Action.choices, db_index=True)
    object_type = models.CharField(max_length=80, blank=True, db_index=True)
    object_id = models.CharField(max_length=64, blank=True)
    object_repr = models.CharField(max_length=200, blank=True)
    details = models.JSONField(default=dict, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=300, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-timestamp"]
        indexes = [models.Index(fields=["object_type", "object_id"])]

    def __str__(self):
        return f"{self.timestamp:%Y-%m-%d %H:%M} {self.username or 'system'} {self.get_action_display()}"

    def save(self, *args, **kwargs):
        if self.pk:
            raise ValueError("Audit log entries are immutable.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("Audit log entries cannot be deleted.")
