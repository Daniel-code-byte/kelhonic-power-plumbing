from django.contrib.auth import views as auth_views
from django.urls import path

from . import views, views_analytics, views_auth, views_cms, views_crm, views_delete, views_money, views_ops, views_reports, views_users

app_name = "dashboard"

from apps.chatbot import views_dash as chat_views

urlpatterns = [
    path("", views.overview, name="overview"),
    path("analytics/", views_analytics.analytics, name="analytics"),
    # Authentication
    path("login/", views_auth.login_view, name="login"),
    path("logout/", views_auth.logout_view, name="logout"),
    path("password/change/", views_auth.PasswordChangeView.as_view(), name="password_change"),
    path("password/reset/", views_auth.PasswordResetView.as_view(), name="password_reset"),
    path("password/reset/sent/", auth_views.PasswordResetDoneView.as_view(
        template_name="dashboard/auth/password_reset_done.html"), name="password_reset_done"),
    path("password/reset/<uidb64>/<token>/", views_auth.PasswordResetConfirmView.as_view(), name="password_reset_confirm"),
    path("password/reset/complete/", auth_views.PasswordResetCompleteView.as_view(
        template_name="dashboard/auth/password_reset_complete.html"), name="password_reset_complete"),
    # Notifications
    path("notifications/", views.notifications, name="notifications"),
    path("notifications/<int:pk>/open/", views.notification_open, name="notifications_open"),
    path("notifications/mark-all-read/", views.notifications_mark_all, name="notifications_mark_all"),

    # Enquiries
    path("enquiries/", views_crm.enquiry_list, name="enquiries"),
    path("enquiries/export/", views_crm.enquiry_export, name="enquiries_export"),
    path("enquiries/new/", views_crm.enquiry_create, name="enquiries_create"),
    path("enquiries/<uuid:public_id>/", views_crm.enquiry_detail, name="enquiries_detail"),
    path("enquiries/<uuid:public_id>/attachment/", views_crm.enquiry_attachment, name="enquiries_attachment"),
    path("enquiries/<uuid:public_id>/to-client/", views_crm.enquiry_convert_client, name="enquiries_to_client"),
    path("enquiries/<uuid:public_id>/to-project/", views_crm.enquiry_convert_project, name="enquiries_to_project"),
    path("enquiries/<uuid:public_id>/archive/", views_crm.enquiry_archive, name="enquiries_archive"),
    # Clients
    path("clients/", views_crm.client_list, name="clients"),
    path("clients/export/", views_crm.client_export, name="clients_export"),
    path("clients/new/", views_crm.client_form, name="clients_create"),
    path("clients/<uuid:public_id>/", views_crm.client_detail, name="clients_detail"),
    path("clients/<uuid:public_id>/edit/", views_crm.client_form, name="clients_edit"),
    path("clients/<uuid:public_id>/invite/", views_crm.client_invite, name="clients_invite"),
    path("clients/<uuid:public_id>/portal-link/", views_crm.client_portal_link, name="clients_portal_link"),
    path("clients/<uuid:public_id>/archive/", views_crm.client_archive, name="clients_archive"),
    # Quotations
    path("quotations/", views_money.quotation_list, name="quotations"),
    path("quotations/export/", views_money.quotation_export, name="quotations_export"),
    path("quotations/new/", views_money.quotation_form, name="quotations_create"),
    path("quotations/<uuid:public_id>/", views_money.quotation_detail, name="quotations_detail"),
    path("quotations/<uuid:public_id>/edit/", views_money.quotation_form, name="quotations_edit"),
    path("quotations/<uuid:public_id>/pdf/", views_money.quotation_pdf_view, name="quotations_pdf"),
    path("quotations/<uuid:public_id>/action/<slug:action>/", views_money.quotation_action, name="quotations_action"),
    path("quotations/<uuid:public_id>/to-project/", views_money.quotation_to_project, name="quotations_to_project"),
    path("quotations/<uuid:public_id>/to-invoice/", views_money.quotation_to_invoice, name="quotations_to_invoice"),
    # Projects
    path("projects/", views_ops.project_list, name="projects"),
    path("projects/export/", views_ops.project_export, name="projects_export"),
    path("projects/new/", views_ops.project_form, name="projects_create"),
    path("projects/<uuid:public_id>/", views_ops.project_detail, name="projects_detail"),
    path("projects/<uuid:public_id>/edit/", views_ops.project_form, name="projects_edit"),
    path("projects/<uuid:public_id>/action/<slug:action>/", views_ops.project_action, name="projects_action"),
    path("projects/<uuid:public_id>/documents/<int:doc_id>/", views_ops.project_document, name="projects_document"),
    path("projects/<uuid:public_id>/report/", views_ops.project_report, name="projects_report"),
    path("projects/<uuid:public_id>/photos/", views_cms.content_gallery, name="content_gallery"),
    # Employees
    path("employees/", views_ops.employee_list, name="employees"),
    path("employees/export/", views_ops.employee_export, name="employees_export"),
    path("employees/new/", views_ops.employee_form, name="employees_create"),
    path("employees/<uuid:public_id>/", views_ops.employee_detail, name="employees_detail"),
    path("employees/<uuid:public_id>/edit/", views_ops.employee_form, name="employees_edit"),
    path("employees/<uuid:public_id>/documents/<int:doc_id>/", views_ops.employee_document, name="employees_document"),
    # Invoices & payments
    path("invoices/", views_money.invoice_list, name="invoices"),
    path("invoices/export/", views_money.invoice_export, name="invoices_export"),
    path("invoices/new/", views_money.invoice_form, name="invoices_create"),
    path("invoices/<uuid:public_id>/", views_money.invoice_detail, name="invoices_detail"),
    path("invoices/<uuid:public_id>/edit/", views_money.invoice_form, name="invoices_edit"),
    path("invoices/<uuid:public_id>/pdf/", views_money.invoice_pdf_view, name="invoices_pdf"),
    path("invoices/<uuid:public_id>/action/<slug:action>/", views_money.invoice_action, name="invoices_action"),
    path("invoices/<uuid:public_id>/payments/new/", views_money.payment_record, name="payments_record"),
    path("payments/", views_money.payment_list, name="payments"),
    path("payments/export/", views_money.payment_export, name="payments_export"),
    path("payments/<uuid:public_id>/receipt/", views_money.payment_receipt, name="payments_receipt"),
    # Expenses
    path("expenses/", views_money.expense_list, name="expenses"),
    path("expenses/export/", views_money.expense_export, name="expenses_export"),
    path("expenses/new/", views_money.expense_form, name="expenses_create"),
    path("expenses/<uuid:public_id>/edit/", views_money.expense_form, name="expenses_edit"),
    path("expenses/<uuid:public_id>/receipt/", views_money.expense_receipt, name="expenses_receipt"),
    path("expenses/<uuid:public_id>/<slug:decision>/", views_money.expense_decide, name="expenses_decide"),
    # Support
    path("support/", views_ops.ticket_list, name="support"),
    path("support/<uuid:public_id>/", views_ops.ticket_detail, name="support_detail"),
    # Reports
    path("reports/", views_reports.report_hub, name="reports"),
    path("reports/financial-summary.pdf", views_reports.financial_summary, name="reports_financial"),
    path("reports/<slug:key>/", views_reports.report_view, name="reports_view"),
    # Website content (CMS)
    path("content/", views_cms.content_home, name="content"),
    path("content/site/<slug:section>/", views_cms.content_site, name="content_site"),
    path("content/country/<str:code>/", views_cms.content_country, name="content_country"),
    path("content/services/<int:pk>/", views_cms.content_service, name="content_service"),
    path("content/legal/<slug:kind>/", views_cms.content_legal, name="content_legal"),
    path("content/messages/", views_cms.contact_messages, name="content_messages"),
    path("content/assistant/", chat_views.chat_questions, name="content_assistant"),
    path("content/prices/publish/", views_cms.content_prices_publish, name="content_prices_publish"),
    path("content/<slug:kind>/", views_cms.content_collection, name="content_collection"),
    path("content/<slug:kind>/new/", views_cms.content_collection_form, name="content_collection_new"),
    path("content/<slug:kind>/<int:pk>/", views_cms.content_collection_form, name="content_collection_edit"),
    # Careers
    path("careers/", views_cms.vacancy_list, name="careers"),
    path("careers/new/", views_cms.vacancy_form, name="careers_create"),
    path("careers/<int:pk>/edit/", views_cms.vacancy_form, name="careers_edit"),
    path("careers/<int:pk>/applications/", views_cms.application_list, name="careers_applications"),
    path("careers/<int:pk>/archive/", views_cms.vacancy_archive, name="careers_archive"),
    path("careers/applications/<uuid:public_id>/", views_cms.application_detail, name="careers_application"),
    path("careers/applications/<uuid:public_id>/cv/", views_cms.application_cv, name="careers_cv"),
    # Administration
    path("users/", views_users.user_list, name="users"),
    path("users/new/", views_users.user_create, name="users_create"),
    path("users/<uuid:public_id>/", views_users.user_edit, name="users_edit"),
    path("users/<uuid:public_id>/toggle-active/", views_users.user_toggle_active, name="users_toggle"),
    path("users/<uuid:public_id>/temporary-password/", views_users.user_temp_password, name="users_temp_password"),
    path("users/<uuid:public_id>/send-reset/", views_users.user_send_reset, name="users_send_reset"),
    path("roles/", views.roles, name="roles"),
    path("settings/", views_cms.content_home, name="settings"),
    path("delete/<slug:kind>/<str:key>/", views_delete.delete_record, name="delete"),
    path("enquiries/<uuid:public_id>/edit/", views_crm.enquiry_edit, name="enquiries_edit"),
    path("payments/<uuid:public_id>/edit/", views_money.payment_edit, name="payments_edit"),
    path("audit-logs/", views.audit_logs, name="audit_logs"),
]
