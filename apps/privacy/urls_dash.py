from django.urls import path

from . import views

app_name = "privacy_dash"

urlpatterns = [
    path("privacy/requests/", views.dash_list, name="list"),
    path("privacy/requests/<uuid:public_id>/", views.dash_detail, name="detail"),
]
