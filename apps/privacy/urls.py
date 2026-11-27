from django.urls import path

from . import views

app_name = "privacy"

urlpatterns = [
    path("privacy/request/", views.data_request, name="request"),
    path("privacy/request/sent/", views.request_sent, name="request_sent"),
    path("privacy/request/confirm/<str:token>/", views.request_verify, name="request_verify"),
    path("email/unsubscribe/<str:token>/", views.unsubscribe, name="unsubscribe"),
]
