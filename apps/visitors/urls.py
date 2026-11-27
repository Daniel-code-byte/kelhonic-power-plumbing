from django.urls import path

from . import views

app_name = "visitors"
urlpatterns = [path("visitors/", views.visitors, name="dashboard")]
