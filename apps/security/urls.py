from django.urls import path

from . import views

app_name = "security"

urlpatterns = [
    path("login/verify/", views.verify, name="verify"),
    path("security/two-step/", views.two_step, name="two_step"),
    path("security/two-step/reset/<int:user_id>/", views.reset_two_step, name="reset_two_step"),
    path("security/alerts/", views.alerts, name="alerts"),
    path("security/alerts/<int:pk>/", views.alert_update, name="alert_update"),
    path("system/", views.status, name="status"),
]
