from django.urls import path

from . import views

app_name = "etims"

urlpatterns = [
    path("etims/", views.submissions, name="submissions"),
    path("etims/settings/", views.settings_page, name="settings"),
    path("etims/items/new/", views.item_form, name="item_new"),
    path("etims/items/<int:pk>/", views.item_form, name="item_edit"),
]
