from django.urls import path

from . import views, views_chat, views_request
from . import views_areas, views_jobs

app_name = "network"

urlpatterns = [
    path("find/", views.find, name="find"),
    path("request/", views_request.request_new, name="request"),
    path("prices/", views_request.prices, name="prices"),
    path("request/<str:token>/", views_request.request_status, name="request_status"),
    path("request/<str:token>/poll/", views_request.request_poll, name="request_poll"),
    path("request/<str:token>/cancel/", views_request.request_cancel, name="request_cancel"),
    path("request/<str:token>/alerts/", views_request.request_push, name="request_push"),
    path("find/<slug:slug>/", views.profile, name="profile"),
    path("find/<slug:slug>/whatsapp/", views.whatsapp, name="whatsapp"),
    path("find/<slug:slug>/track/<str:kind>/", views.track, name="track"),
    path("areas/", views_areas.areas_index, name="areas"),
    path("electricians/<slug:slug>/", views_areas.town_page, {"trade": "electricians"}, name="town_electricians"),
    path("plumbers/<slug:slug>/", views_areas.town_page, {"trade": "plumbers"}, name="town_plumbers"),
    path("verify/", views.verify, name="verify"),
    path("report-payment/", views.report_payment, name="report_payment"),
    path("review/<str:token>/", views.review, name="review"),
    path("review/<str:token>/google/", views.google_review, name="google_review"),
    path("job/<str:token>/live/", views_jobs.job_card_live, name="job_card_live"),
    path("job/<str:token>/chat/", views_chat.customer_chat, name="job_card_chat"),
    path("job/<str:token>/", views_jobs.job_card, name="job_card"),
]
