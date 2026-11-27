import logging

from . import tracking

logger = logging.getLogger(__name__)


class VisitorAnalyticsMiddleware:
    """Counts public page views on our own server: no cookies, no IP stored, no third parties."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        token = tracking.current_request.set(request)
        try:
            response = self.get_response(request)
            try:
                if tracking.should_record(request, response):
                    tracking.record_view(request)
            except Exception:  # noqa: BLE001  analytics must never break a page
                logger.exception("Could not record page view")
            return response
        finally:
            tracking.current_request.reset(token)
