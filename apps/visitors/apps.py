from django.apps import AppConfig


class VisitorsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.visitors"
    verbose_name = "Visitor analytics"

    def ready(self):
        from . import signals  # noqa: F401
