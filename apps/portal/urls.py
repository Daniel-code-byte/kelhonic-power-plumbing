from django.contrib.auth import views as auth_views
from django.urls import path

from . import views, views_customer

app_name = "portal"

urlpatterns = [
    path("", views.home, name="home"),
    path("login/", views.login_view, name="login"),
    path("login/phone/", views_customer.phone_signin, name="phone_signin"),
    path("jobs/", views_customer.jobs, name="jobs"),
    path("refer/", views_customer.refer, name="refer"),
    path("logout/", views.logout_view, name="logout"),
    path("register/", views.register, name="register"),
    path("activate/<uidb64>/<token>/", views.activate, name="activate"),
    path("password/reset/", views.PasswordResetView.as_view(), name="password_reset"),
    path("password/reset/sent/", auth_views.PasswordResetDoneView.as_view(template_name="portal/auth/password_reset_done.html"),
         name="password_reset_done"),
    path("password/set/<uidb64>/<token>/", views.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("enquiries/", views.enquiries, name="enquiries"),
    path("quotations/", views.quotations, name="quotations"),
    path("quotations/<uuid:public_id>/", views.quotation_detail, name="quotation_detail"),
    path("quotations/<uuid:public_id>/pdf/", views.quotation_pdf_view, name="quotation_pdf"),
    path("quotations/<uuid:public_id>/respond/", views.quotation_respond, name="quotation_respond"),
    path("quotations/<uuid:public_id>/sign/", views.quotation_sign, name="quotation_sign"),
    path("projects/", views.projects, name="projects"),
    path("projects/<uuid:public_id>/", views.project_detail, name="project_detail"),
    path("projects/<uuid:public_id>/documents/<int:doc_id>/", views.project_document, name="project_document"),
    path("invoices/", views.invoices, name="invoices"),
    path("invoices/<uuid:public_id>/", views.invoice_detail, name="invoice_detail"),
    path("invoices/<uuid:public_id>/pdf/", views.invoice_pdf_view, name="invoice_pdf"),
    path("invoices/<uuid:public_id>/pay/", views.invoice_pay, name="invoice_pay"),
    path("pay/<str:token>/", views.invoice_pay_link, name="invoice_pay_link"),
    path("payments/", views.payments, name="payments"),
    path("payments/<uuid:public_id>/receipt/", views.payment_receipt, name="payment_receipt"),
    path("receipt/<str:token>/", views.receipt_view, name="receipt"),
    path("receipt/<str:token>/pdf/", views.receipt_pdf_view, name="receipt_pdf"),
    path("payments/paystack/callback/", views.paystack_callback, name="paystack_callback"),
    path("payments/paystack/webhook/", views.paystack_webhook, name="paystack_webhook"),
    path("support/", views.support, name="support"),
    path("support/<uuid:public_id>/", views.support_detail, name="support_detail"),
    path("profile/", views.profile, name="profile"),
]
