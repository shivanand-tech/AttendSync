from django.urls import path
from . import views

app_name = 'reports'

urlpatterns = [
    path('', views.report_hub_view, name='hub'),
    path('export/', views.export_report_view, name='export'),
    path('api/analytics/', views.analytics_api_view, name='analytics_api'),
]
