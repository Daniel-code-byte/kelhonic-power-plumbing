"""Dashboard page: what visitors ask the chat assistant, and what it couldn't answer."""
from datetime import timedelta

from django.db.models import Count
from django.shortcuts import render
from django.utils import timezone

from apps.accounts.permissions import Perm, dashboard_required
from apps.dashboard.listing import Filter, build_list

from .models import RETENTION_DAYS, ChatLog

TOPIC_LABELS = {
    "open": "Opened chat", "greeting": "Greeting", "thanks": "Thanks", "bye": "Goodbye", "identity": "Asked if it's a bot",
    "about": "About the company", "services": "Services", "find": "Find a technician", "quote": "Quote",
    "pay": "Paying an invoice", "verify": "Receipt check", "report": "Payment concern", "contact": "Contact details",
    "location": "Office location", "hours": "Opening hours", "coverage": "Areas covered", "careers": "Careers",
    "join": "Joining as a technician", "portal": "Client portal", "human": "Asked for a person", "message": "Leave a message",
    "safety": "Safety tips", "projects": "Projects", "language": "Language", "warranty": "Warranty",
    "emergency_help": "Emergency", "faq": "Answered from FAQs", "article": "Pointed to an article", "unknown": "Not understood",
    "cancel": "Cancelled", "error": "Error",
}


def topic_label(code):
    if code in TOPIC_LABELS:
        return TOPIC_LABELS[code]
    kind, _, rest = code.partition(":")
    names = {"task": "Task", "safety": "Safety", "service": "Service", "cmd": "Menu"}
    return f"{names.get(kind, kind.title())}: {rest.replace('_', ' ').replace('-', ' ')}" if rest else code


@dashboard_required(Perm.MANAGE_CONTENT, Perm.MANAGE_ENQUIRIES)
def chat_questions(request):
    since = timezone.now() - timedelta(days=30)
    recent = ChatLog.objects.filter(created_at__gte=since)
    total = recent.count()
    unanswered = recent.filter(answered=False).count()
    top_topics = [(topic_label(r["topic"]), r["n"]) for r in
                  recent.exclude(topic__in=["open", "unknown"]).values("topic").annotate(n=Count("id")).order_by("-n")[:8]]
    missed = list(recent.filter(answered=False, topic="unknown").exclude(question__startswith="[")
                  .values("question").annotate(n=Count("id")).order_by("-n", "question")[:10])
    topics = sorted({t for t in ChatLog.objects.values_list("topic", flat=True).distinct()})
    qs, page, ctx = build_list(
        request, ChatLog.objects.all(), search_fields=["question"],
        filters=[Filter("answered", "Answered", "answered", [("True", "Answered"), ("False", "Not answered")], "All answers"),
                 Filter("topic", "Topic", "topic", [(t, topic_label(t)) for t in topics], "All topics"),
                 Filter("lang", "Language", "language", [("en", "English"), ("sw", "Kiswahili")], "All languages")],
        order=["-created_at"])
    ctx.update({
        "page_title": "Chat assistant",
        "page_intro": f"What visitors ask the website assistant. No names, phone numbers or emails are kept; "
                      f"questions are deleted after {RETENTION_DAYS} days.",
        "empty_icon": "chat-dots", "empty_title": "No questions yet",
        "empty_text": "Questions typed into the website chat assistant appear here.",
        "search_placeholder": "Search questions", "crumbs": [("Website content", "/dashboard/content/"), ("Chat assistant", None)],
        "stats": {"total": total, "unanswered": unanswered, "rate": round(100 * (total - unanswered) / total) if total else None},
        "top_topics": top_topics, "missed": missed, "topic_label": topic_label,
    })
    for obj in ctx["page_obj"]:
        obj.topic_name = topic_label(obj.topic)
    return render(request, "dashboard/content/assistant.html", ctx)
