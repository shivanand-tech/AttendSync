from django.urls import path
from . import views

app_name = 'events'

urlpatterns = [
    path('', views.event_list, name='event_list'),
    path('new/', views.event_create, name='event_create'),
    path('history/', views.import_history_list, name='import_history_list'),
    path('<uuid:event_id>/', views.event_detail, name='event_detail'),
    path('<uuid:event_id>/edit/', views.event_edit, name='event_edit'),
    path('<uuid:event_id>/import/', views.event_import_upload, name='event_import_upload'),
    path('<uuid:event_id>/export-csv/', views.export_participants_csv, name='export_participants_csv'),
    path('batch/<uuid:batch_id>/preview/', views.batch_preview, name='batch_preview'),
    path('batch/<uuid:batch_id>/commit/', views.batch_commit, name='batch_commit'),
    path('batch/<uuid:batch_id>/certify/', views.batch_certify, name='batch_certify'),
    path('batch/<str:batch_id>/download/', views.batch_file_download, name='batch_file_download'),
    path('participant/<uuid:participant_id>/toggle-verify/', views.participant_toggle_verify, name='participant_toggle_verify'),
]
