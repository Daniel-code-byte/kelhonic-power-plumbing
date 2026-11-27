from django.urls import path

from . import views_dash as v

app_name = "money"

urlpatterns = [
    path("refunds/", v.refund_list, name="refunds"),
    path("refunds/<uuid:public_id>/", v.refund_detail, name="refund"),
    path("payments/<uuid:public_id>/refund/", v.refund_new, name="refund_new"),
    path("payments/reconciliation/", v.reconciliation, name="reconciliation"),
]
