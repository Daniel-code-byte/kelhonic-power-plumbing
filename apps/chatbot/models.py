"""
What visitors ask the website chat assistant, so the team can see common
questions and the ones the assistant could not answer.

Privacy: no names, phone numbers, emails or IP addresses are kept. Answers
typed into a form step (name, phone, description...) are stored only as
"[form step]"; phone numbers and emails inside free questions are masked.
Rows older than RETENTION_DAYS are deleted automatically.
"""
from django.db import models

RETENTION_DAYS = 90


class ChatLog(models.Model):
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    visitor = models.CharField(max_length=16, db_index=True, help_text="Anonymous code that changes every day")
    language = models.CharField(max_length=5, default="en")
    page = models.CharField(max_length=200, blank=True)
    question = models.CharField(max_length=300)
    topic = models.CharField(max_length=40, db_index=True)
    answered = models.BooleanField(default=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "chat question"

    def __str__(self):
        return f"{self.created_at:%Y-%m-%d %H:%M} · {self.topic}"
