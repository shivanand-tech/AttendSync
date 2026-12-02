from django.urls import path
from . import views

app_name = 'integrity'

urlpatterns = [
    path('report/<str:report_id>/', views.anomaly_report_detail_view, name='anomaly_report_detail'),
    path('report/<str:report_id>/review/', views.submit_human_review_view, name='submit_human_review'),
    path('scan/<uuid:ticket_id>/', views.trigger_anomaly_scan_view, name='trigger_anomaly_scan'),
    path('issue-certificate/<uuid:ticket_id>/', views.issue_certificate_view, name='issue_certificate'),
    path('certificate/<str:certificate_id>/', views.certificate_detail_view, name='certificate_detail'),
    path('certificate/<str:certificate_id>/download/', views.download_certificate_pdf_view, name='download_certificate_pdf'),
    path('certificate/<str:certificate_id>/revoke/', views.revoke_certificate_view, name='revoke_certificate'),
    path('verify/<str:verification_code>/', views.public_verify_certificate_view, name='public_verify_certificate'),
    path('check-hash/', views.hash_verification_tool_view, name='hash_checker'),
]
