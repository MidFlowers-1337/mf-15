"""
URL 路由配置
"""
from django.urls import path
from . import views

app_name = 'inventory'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('login/', views.user_login, name='login'),
    path('logout/', views.user_logout, name='logout'),

    path('supplies/', views.supply_list, name='supply_list'),
    path('supplies/<int:pk>/', views.supply_detail, name='supply_detail'),
    path('supplies/<int:pk>/reserve/', views.reservation_create, name='reservation_create'),

    path('my-reservations/', views.my_reservations, name='my_reservations'),
    path('reservations/<int:pk>/cancel/', views.reservation_cancel, name='reservation_cancel'),
    path('reservations/<int:pk>/request-return/', views.reservation_request_return, name='reservation_request_return'),

    path('admin/categories/', views.category_list, name='category_list'),
    path('admin/categories/add/', views.category_create, name='category_create'),
    path('admin/categories/<int:pk>/edit/', views.category_update, name='category_update'),
    path('admin/categories/<int:pk>/delete/', views.category_delete, name='category_delete'),

    path('admin/supplies/', views.admin_supply_list, name='admin_supply_list'),
    path('admin/supplies/add/', views.supply_create, name='supply_create'),
    path('admin/supplies/<int:pk>/edit/', views.supply_update, name='supply_update'),
    path('admin/supplies/<int:pk>/delete/', views.supply_delete, name='supply_delete'),
    path('admin/supplies/import-csv/', views.supply_csv_import, name='supply_csv_import'),

    path('admin/reservations/', views.admin_reservation_list, name='admin_reservation_list'),
    path('admin/reservations/<int:pk>/review/', views.reservation_review, name='reservation_review'),
    path('admin/reservations/<int:pk>/approve/', views.reservation_approve, name='reservation_approve'),
    path('admin/reservations/<int:pk>/reject/', views.reservation_reject, name='reservation_reject'),
    path('admin/reservations/<int:pk>/pick/', views.reservation_pick, name='reservation_pick'),
    path('admin/reservations/<int:pk>/return/', views.reservation_return, name='reservation_return'),

    path('admin/low-stock/', views.low_stock_alert, name='low_stock_alert'),
    path('admin/logs/', views.operation_log_list, name='operation_log_list'),
]
