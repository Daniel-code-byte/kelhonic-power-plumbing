from django.urls import path

from . import views

app_name = "stock"

urlpatterns = [
    path("stock/", views.stock_list, name="list"),
    path("stock/materials/new/", views.material_form, name="material_new"),
    path("stock/materials/<uuid:public_id>/", views.material_detail, name="material"),
    path("stock/materials/<uuid:public_id>/edit/", views.material_form, name="material_edit"),
    path("stock/suppliers/", views.supplier_list, name="suppliers"),
    path("stock/suppliers/new/", views.supplier_form, name="supplier_new"),
    path("stock/suppliers/<int:pk>/", views.supplier_form, name="supplier_edit"),
    path("stock/orders/", views.order_list, name="orders"),
    path("stock/orders/new/", views.order_form, name="order_new"),
    path("stock/orders/<uuid:public_id>/", views.order_detail, name="order"),
    path("stock/orders/<uuid:public_id>/edit/", views.order_form, name="order_edit"),
    path("stock/jobs/<uuid:public_id>/materials/", views.job_materials, name="job_materials"),
]
