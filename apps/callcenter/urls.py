from django.urls import path

from . import views

app_name = "callcenter"

urlpatterns = [
    path("", views.request_callback, name="request"),
    path("received/", views.received, name="received"),
]
