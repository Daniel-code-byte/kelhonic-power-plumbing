from django.shortcuts import render
from django.template import loader
from django.http import HttpResponseServerError


def page_not_found(request, exception=None):
    return render(request, "404.html", status=404)


def server_error(request):
    # Deliberately avoid context processors / DB access: the DB may be the
    # very thing that failed.
    template = loader.get_template("500.html")
    return HttpResponseServerError(template.render())


def permission_denied(request, exception=None):
    return render(request, "403.html", status=403)


def bad_request(request, exception=None):
    """400 page. Falls back to plain HTML when the full page can't be built, e.g. for a request with a forged Host
    header (anything that reads the host would fail again and turn a harmless 400 into a 500 and an error alert)."""
    from django.http import HttpResponseBadRequest
    from django.shortcuts import render
    try:
        return render(request, "400.html", status=400)
    except Exception:  # noqa: BLE001
        return HttpResponseBadRequest(
            "<!doctype html><meta charset=utf-8><title>Bad request</title>"
            "<h1>Bad request</h1><p>The request could not be understood.</p>", content_type="text/html")
