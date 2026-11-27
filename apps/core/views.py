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
