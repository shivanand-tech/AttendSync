from django.urls import path
from . import views

app_name = 'medical'

urlpatterns = [
    path('upload/<uuid:ticket_id>/', views.document_upload_view, name='document_upload'),
    path('review/<str:document_id>/', views.side_by_side_review_view, name='side_by_side_review'),
    path('save-corrections/<str:document_id>/', views.save_corrections_view, name='save_corrections'),
    path('verify/<str:document_id>/', views.verify_document_view, name='verify_document'),
    path('download-pdf/<str:document_id>/', views.download_transcription_pdf_view, name='download_transcription_pdf'),
    path('scan/<str:document_id>/', views.serve_original_scan_view, name='serve_original_scan'),
    path('retry-ocr/<str:document_id>/', views.retry_ocr_view, name='retry_ocr'),
]
