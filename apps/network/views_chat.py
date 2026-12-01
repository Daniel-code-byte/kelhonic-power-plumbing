"""Job chat endpoints (JSON) for the customer's job card, the technician's field app and the office."""
import json

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache

from apps.accounts.permissions import Perm, dashboard_required
from apps.core.utils import is_rate_limited

from . import chat, services
from .models import FieldJob, Professional


def _handle(request, job, sender):
    if request.method == "POST":
        if is_rate_limited(request, "job_chat"):
            return JsonResponse({"error": "Too many messages. Please wait a little."}, status=429)
        try:
            body = request.POST.get("body")
            if body is None:
                body = json.loads(request.body.decode() or "{}").get("body", "")
            chat.post(job, sender, body, author=request.user if request.user.is_authenticated else None)
        except (ValueError, ValidationError) as e:
            msg = " ".join(e.messages) if isinstance(e, ValidationError) else "That message couldn't be read."
            return JsonResponse({"error": msg}, status=400)
    try:
        since = int(request.GET.get("since", 0))
    except ValueError:
        since = 0
    return JsonResponse(chat.payload(job, sender, since))


@never_cache
def customer_chat(request, token):
    job = services.job_from_card_token(token)
    if job is None:
        raise Http404
    return _handle(request, job, "customer")


@never_cache
@dashboard_required(Perm.FIELD_WORK)
def technician_chat(request, public_id):
    pro = Professional.objects.filter(employee__user=request.user).first()
    job = get_object_or_404(FieldJob.objects.select_related("professional"), public_id=public_id)
    if pro is None or job.professional_id != pro.pk:
        raise PermissionDenied
    return _handle(request, job, "technician")


@never_cache
@dashboard_required(Perm.VIEW_NETWORK, Perm.MANAGE_NETWORK)
def office_chat(request, public_id):
    from apps.accounts.permissions import has_perm
    job = get_object_or_404(FieldJob.objects.select_related("professional"), public_id=public_id)
    if request.method == "POST" and not has_perm(request.user, Perm.MANAGE_NETWORK):
        raise PermissionDenied
    return _handle(request, job, "office")
