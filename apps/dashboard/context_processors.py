from django.conf import settings

from apps.accounts.permissions import get_permissions, is_dashboard_user
from apps.notifications.models import Notification

from .navigation import build_nav


def dashboard_context(request):
    """Sidebar, permissions and unread notifications — only on dashboard pages."""
    if not request.path.startswith("/dashboard/"):
        return {}
    user = request.user
    if not user.is_authenticated or not is_dashboard_user(user):
        return {}
    match = getattr(request, "resolver_match", None)
    unread = Notification.objects.filter(recipient=user, is_read=False)
    from apps.accounts.permissions import Perm, has_perm
    from apps.enquiries.models import Enquiry

    new_enquiries = Enquiry.objects.filter(status=Enquiry.Status.NEW, is_archived=False).count() \
        if has_perm(user, Perm.VIEW_ENQUIRIES) else 0
    from apps.network.models import FieldJob
    jobs_waiting = FieldJob.objects.filter(status__in=["logged", "completed"]).count() \
        if has_perm(user, Perm.MANAGE_NETWORK) else 0
    from apps.network.models import JobRequest
    requests_waiting = JobRequest.objects.filter(status=JobRequest.Status.NO_TECHNICIAN, office_handled_at__isnull=True).count() \
        if has_perm(user, Perm.MANAGE_NETWORK) else 0
    calls_waiting = 0
    if has_perm(user, Perm.CALL_CENTER):
        from django.db.models import Q
        from django.utils import timezone
        from apps.callcenter.models import CallbackRequest
        calls_waiting = CallbackRequest.objects.filter(status__in=CallbackRequest.OPEN).filter(
            Q(assigned_to__isnull=True) | Q(assigned_to=user, due_at__lte=timezone.now())).count()
    claims_open = 0
    if has_perm(user, Perm.CUSTOMER_CARE):
        from apps.care.models import WarrantyClaim
        claims_open = WarrantyClaim.objects.filter(status__in=[WarrantyClaim.Status.NEW]).count()
    refunds_waiting = 0
    if has_perm(user, Perm.MANAGE_REFUNDS):
        from apps.finance.models import Refund
        refunds_waiting = Refund.objects.filter(status=Refund.Status.REQUESTED).exclude(requested_by=user).count()
    flags_open = 0
    if has_perm(user, Perm.VIEW_SYSTEM):
        from apps.security.models import FraudFlag
        flags_open = FraudFlag.objects.filter(status="open_flag", severity__in=["high", "medium"]).count()
    etims_failed = 0
    if has_perm(user, Perm.MANAGE_ETIMS):
        from apps.etims.models import EtimsSubmission
        etims_failed = EtimsSubmission.objects.filter(status="failed").count()
    low_stock = 0
    if has_perm(user, Perm.MANAGE_STOCK):
        from apps.stock.services import low_stock as _low
        low_stock = _low().count()
    data_requests = 0
    if has_perm(user, Perm.MANAGE_PRIVACY):
        from apps.privacy.models import DataRequest
        data_requests = DataRequest.objects.filter(status__in=["open", "in_progress"]).count()
    return {
        "data_requests_count": data_requests,
        "low_stock_count": low_stock,
        "etims_failed_count": etims_failed,
        "flags_open_count": flags_open,
        "refunds_waiting_count": refunds_waiting,
        "claims_open_count": claims_open,
        "calls_waiting_count": calls_waiting,
        "jobs_waiting_count": jobs_waiting,
        "requests_waiting_count": requests_waiting,
        "dash_nav": build_nav(user, match.view_name if match else ""),
        "dash_perms": get_permissions(user),
        "unread_count": unread.count(),
        "new_enquiries_count": new_enquiries,
        "latest_notifications": unread[:5],
        "admin_url": "/" + settings.ADMIN_URL if user.is_superuser else "",
    }
