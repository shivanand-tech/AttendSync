from django.urls import path
from . import views

app_name = 'notifications'

urlpatterns = [
    path('', views.notification_list_view, name='list'),
    path('<uuid:notification_id>/read/', views.mark_as_read_view, name='mark_read'),
    path('mark-all-read/', views.mark_all_read_view, name='mark_all_read'),
    path('api/unread-count/', views.unread_count_api_view, name='unread_count'),
    path('preferences/', views.notification_preferences_view, name='preferences'),
]
