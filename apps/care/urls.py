from django.urls import path

from . import views

app_name = "care"

urlpatterns = [
    path("maintenance-plans/", views.plans, name="plans"),
    path("maintenance-plans/<slug:slug>/", views.plan_request, name="plan"),
    path("track-request/", views.track, name="track"),
]
