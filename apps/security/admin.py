from django.contrib import admin

from .models import BackupRecord, ErrorEvent, FraudFlag, JobRun


@admin.register(FraudFlag)
class FraudFlagAdmin(admin.ModelAdmin):
    list_display = ("title", "rule", "severity", "status", "created_at")
    list_filter = ("rule", "severity", "status")


@admin.register(BackupRecord)
class BackupRecordAdmin(admin.ModelAdmin):
    list_display = ("started_at", "status", "method", "size_bytes")


@admin.register(ErrorEvent)
class ErrorEventAdmin(admin.ModelAdmin):
    list_display = ("exception", "location", "count", "last_seen", "is_resolved")


@admin.register(JobRun)
class JobRunAdmin(admin.ModelAdmin):
    list_display = ("name", "started_at", "ok")
