from django.apps import AppConfig


class SecurityConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.security"
    verbose_name = "Security and reliability"

    def ready(self):
        from django.core.signals import got_request_exception

        from .monitoring import capture_exception
        got_request_exception.connect(capture_exception, dispatch_uid="kp_capture_exception")
