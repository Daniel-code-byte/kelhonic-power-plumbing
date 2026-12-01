"""Safaricom calls these with the result of an M-Pesa payout (see finance/mpesa.py)."""
import hmac
import json

from django.conf import settings
from django.http import Http404, JsonResponse
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from . import mpesa


@csrf_exempt
@require_POST
def b2c_callback(request, secret, kind):
    expected = settings.MPESA.get("callback_secret") or ""
    if not expected or kind not in ("result", "timeout") or not hmac.compare_digest(secret, expected):
        raise Http404
    try:
        data = json.loads(request.body.decode() or "{}")
    except ValueError:
        return JsonResponse({"ResultCode": 1, "ResultDesc": "Bad JSON"}, status=400)
    mpesa.handle_result(data, kind)
    # Safaricom only needs to know we received it.
    return JsonResponse({"ResultCode": 0, "ResultDesc": "Accepted"})
