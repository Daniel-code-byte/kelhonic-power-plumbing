from django.shortcuts import redirect
from django.urls import reverse


class ForcePasswordChangeMiddleware:
    """Users created with a temporary password must set their own before using the dashboard."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated and getattr(user, "must_change_password", False):
            path = request.path
            allowed = (reverse("dashboard:password_change"), reverse("dashboard:logout"))
            if path.startswith("/dashboard/") and path not in allowed:
                return redirect("dashboard:password_change")
        return self.get_response(request)
