from django.urls import path

from . import views_contracts as v

app_name = "contracts"

urlpatterns = [
    path("contracts/", v.contract_list, name="list"),
    path("contracts/new/", v.contract_form, name="new"),
    path("contracts/<uuid:public_id>/", v.contract_detail, name="detail"),
    path("contracts/<uuid:public_id>/edit/", v.contract_form, name="edit"),
]
