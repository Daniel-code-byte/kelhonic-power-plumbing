from django.urls import path

from . import views_dash as v

app_name = "calls"

urlpatterns = [
    path("calls/", v.queue, name="queue"),
    path("calls/new/", v.new_request, name="new"),
    path("calls/received/", v.inbound, name="inbound"),
    path("calls/<uuid:public_id>/", v.detail, name="detail"),
]
