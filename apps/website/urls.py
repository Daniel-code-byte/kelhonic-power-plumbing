from django.urls import path
from django.views.generic import TemplateView

from . import views

app_name = "website"

urlpatterns = [
    path("", views.home, name="home"),
    path("about/", views.about, name="about"),
    path("about/team/", views.team, name="team"),
    path("industries/", views.industries, name="industries"),
    path("contact/", views.contact, name="contact"),
    path("faq/", views.faq, name="faq"),
    path("privacy/", views.legal_page, {"kind": "privacy"}, name="privacy"),
    path("terms/", views.legal_page, {"kind": "terms"}, name="terms"),
    path("cookies/", views.legal_page, {"kind": "cookies"}, name="cookies"),
    path("refund-policy/", views.legal_page, {"kind": "refund"}, name="refund"),
    path(
        "robots.txt",
        TemplateView.as_view(template_name="robots.txt", content_type="text/plain"),
        name="robots",
    ),
]
