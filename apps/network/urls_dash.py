from django.urls import path

from . import views_dash as v
from .offline import offline_cacheable
from . import views_jobs as vj
from . import views_perf as vp
from . import views_chat as vc
from . import views_sms as vs

app_name = "netdash"

urlpatterns = [
    path("field/", offline_cacheable(v.field_home), name="field"),
    path("field/status/", v.field_status, name="field_status"),
    path("field/offers/", v.field_offers, name="field_offers"),
    path("field/offers/<int:pk>/accept/", v.offer_accept, name="offer_accept"),
    path("field/offers/<int:pk>/decline/", v.offer_decline, name="offer_decline"),
    path("field/jobs/new/", v.field_job_new, name="field_job_new"),
    path("field/jobs/<uuid:public_id>/", offline_cacheable(v.field_job), name="field_job"),
    path("field/jobs/<uuid:public_id>/location/", v.field_job_location, name="field_job_location"),
    path("field/jobs/<uuid:public_id>/chat/", vc.technician_chat, name="field_job_chat"),
    path("network/technicians/", v.pro_list, name="pros"),
    path("network/technicians/new/", v.pro_form, name="pro_new"),
    path("network/technicians/<uuid:public_id>/", v.pro_form, name="pro_edit"),
    path("field/profile/", vj.field_profile, name="field_profile"),
    path("network/requests/", v.request_list, name="requests"),
    path("network/requests/<uuid:public_id>/", v.request_detail, name="request"),
    path("network/jobs/", v.job_list, name="jobs"),
    path("network/jobs/new/", vj.dispatch, name="dispatch"),
    path("network/schedule/", vj.schedule, name="schedule"),
    path("network/technicians/<uuid:public_id>/verification/", vj.verification, name="verification"),
    path("network/qualifications/<int:pk>/document/", vj.qualification_document, name="qualification_doc"),
    path("network/jobs/<uuid:public_id>/", v.job_detail, name="job"),
    path("network/jobs/<uuid:public_id>/chat/", vc.office_chat, name="job_chat"),
    path("network/text-messages/", vs.sms_list, name="sms"),
    path("network/payouts/", v.payout_list, name="payouts"),
    path("network/performance/", vp.performance, name="performance"),
    path("network/performance/<uuid:public_id>/", vp.performance_pro, name="performance_pro"),
    path("network/performance/<uuid:public_id>/statement.csv", vp.commission_statement, name="commission_statement"),
    path("network/payouts/<uuid:public_id>/pay/", v.payout_pay, name="payout_pay"),
    path("network/payouts/<uuid:public_id>/mpesa/", v.payout_mpesa, name="payout_mpesa"),
    path("network/coverage/", v.coverage, name="coverage"),
    path("network/coverage/<int:pk>/", v.region_towns, name="region"),
    path("network/coverage/towns/new/", v.town_form, name="town_new"),
    path("network/coverage/towns/<int:pk>/", v.town_form, name="town_edit"),
    path("network/integrity/", v.integrity, name="integrity"),
]
