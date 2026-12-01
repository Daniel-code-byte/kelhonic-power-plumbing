"""Dashboard: every text message the site has sent, and what it cost."""
import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.shortcuts import render
from django.utils import timezone

from apps.accounts.permissions import Perm, dashboard_required
from apps.dashboard.listing import Filter, build_list
from apps.notifications.models import SmsMessage
from apps.notifications.sms import sms_enabled


def _cost(text):
    m = re.match(r"\s*([A-Z]{3})\s*([\d.]+)", text or "")
    if not m:
        return None, Decimal("0")
    try:
        return m.group(1), Decimal(m.group(2))
    except InvalidOperation:
        return None, Decimal("0")


@dashboard_required(Perm.VIEW_FINANCIALS, Perm.MANAGE_NETWORK)
def sms_list(request):
    since = timezone.now() - timedelta(days=30)
    totals = defaultdict(Decimal)
    sent30 = 0
    for m in SmsMessage.objects.filter(created_at__gte=since, status=SmsMessage.Status.SENT).only("cost"):
        cur, amount = _cost(m.cost)
        sent30 += 1
        if cur:
            totals[cur] += amount
    qs, page, ctx = build_list(request, SmsMessage.objects.all(), search_fields=["to", "body", "purpose"],
                               filters=[Filter("status", "Status", "status", SmsMessage.Status.choices, "All")],
                               order=["-created_at"])
    ctx.update({"page_title": "Text messages", "enabled": sms_enabled(), "sent30": sent30,
                "totals": sorted(totals.items()), "crumbs": [("Text messages", None)],
                "page_intro": "Every SMS the site sends to customers, with the cost Africa's Talking reports.",
                "empty_icon": "chat-square-text", "empty_title": "No text messages yet",
                "empty_text": "Messages appear here once SMS is switched on and customers use the site.",
                "search_placeholder": "Number or text"})
    return render(request, "network/dash/sms_list.html", ctx)
