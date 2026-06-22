"""
主 URL 配置
"""
from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('django-admin/', admin.site.urls),
    path('', include('lab_management.inventory.urls')),
]
