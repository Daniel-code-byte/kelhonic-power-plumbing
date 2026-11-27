from django.urls import path

from . import views

app_name = "enquiries"

urlpatterns = [
    path("", views.request_quote, name="request"),
    path("received/", views.request_received, name="received"),
]
