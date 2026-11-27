from django.contrib import admin

from .models import ChatLog


@admin.register(ChatLog)
class ChatLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "topic", "answered", "language", "question", "page")
    list_filter = ("answered", "topic", "language")
    search_fields = ("question",)
    readonly_fields = [f.name for f in ChatLog._meta.fields]

    def has_add_permission(self, request):
        return False
