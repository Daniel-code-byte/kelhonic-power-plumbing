"""JSON endpoint for the website chat assistant."""
import hashlib
import json
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.core.utils import is_rate_limited

from . import engine
from .models import RETENTION_DAYS, ChatLog


def _visitor(request):
    if not request.session.session_key:
        request.session.save()
    raw = f"{request.session.session_key}:{timezone.localdate()}:{settings.SECRET_KEY}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


def _purge_old_logs():
    if cache.add("chatbot:purged", 1, 60 * 60 * 24):
        ChatLog.objects.filter(created_at__lt=timezone.now() - timedelta(days=RETENTION_DAYS)).delete()


@require_POST
def message(request):
    try:
        body = json.loads(request.body.decode() or "{}")
    except (ValueError, UnicodeDecodeError):
        return JsonResponse({"error": "bad request"}, status=400)
    text = str(body.get("text", ""))[: engine.MAX_TEXT]
    lang = "sw" if body.get("lang") == "sw" else "en"
    page = str(body.get("page", ""))[:200]

    if is_rate_limited(request, "chatbot"):
        r = engine.Reply(lang)
        r.say("You've sent a lot of messages. Please wait a little, or contact our team directly.",
              "Umetuma ujumbe mwingi. Tafadhali subiri kidogo, au wasiliana na timu yetu moja kwa moja.")
        r.chip("Talk to a person", "Ongea na mtu", "/human")
        return JsonResponse(r.data(), status=429)

    reply = engine.respond(request, text, lang, page)

    if text and text != "/start":
        shown = "[form step]" if reply.sensitive else engine.mask(text)
        if text.startswith("/gps"):
            shown = "[shared location]"
        try:
            ChatLog.objects.create(visitor=_visitor(request), language=reply.lang, page=page, question=shown[:300],
                                   topic=reply.topic[:40], answered=reply.answered)
            _purge_old_logs()
        except Exception:  # logging must never break the chat
            pass
    return JsonResponse(reply.data())
