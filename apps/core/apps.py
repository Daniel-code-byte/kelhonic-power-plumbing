from django.apps import AppConfig
from django.db.models.signals import post_migrate


def ensure_cache_table(sender, using="default", **kwargs):
    """Create the shared cache table (production default) after every migrate, if it is missing.

    Runs on every `manage.py migrate`, so a server that migrated before the cache was switched to the
    database still gets the table. Does nothing when another cache (memory, Redis) is configured.
    """
    from django.core.management import call_command
    call_command("createcachetable", database=using, verbosity=0)


class CoreConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.core"
    verbose_name = "Core configuration"

    def ready(self):
        from .images import connect
        connect()
        post_migrate.connect(ensure_cache_table, sender=self, dispatch_uid="kp-ensure-cache-table")
