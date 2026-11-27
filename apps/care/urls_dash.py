from django.urls import path

from . import views

app_name = "caredash"

urlpatterns = [
    path("care/claims/", views.claim_list, name="claims"),
    path("care/claims/<uuid:public_id>/", views.claim_detail, name="claim"),
    path("care/plans/", views.plan_admin, name="plans_admin"),
    path("care/plans/new/", views.plan_form, name="plan_new"),
    path("care/plans/<int:pk>/edit/", views.plan_form, name="plan_edit"),
    path("care/plans/subscriptions/<uuid:public_id>/", views.subscription_detail, name="subscription"),
]
