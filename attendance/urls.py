"""
Attendance App URL Configuration
"""

from django.urls import path
from . import views

app_name = 'attendance'

urlpatterns = [
    # Student
    path('student/', views.student_attendance_dashboard, name='student_dashboard'),

    # Lecturer
    path('lecturer/', views.lecturer_attendance_dashboard, name='lecturer_dashboard'),
    path('sessions/create/', views.session_create_view, name='session_create'),
    path('sessions/<int:session_id>/mark/', views.attendance_marking_view, name='mark_attendance'),
    path('sessions/<int:session_id>/', views.session_detail_view, name='session_detail'),
    path('records/<int:record_id>/correct/', views.request_correction_view, name='request_correction'),

    # HOD & Admin
    path('hod/', views.hod_attendance_dashboard, name='hod_dashboard'),
    path('corrections/<int:request_id>/review/', views.hod_review_correction_view, name='hod_review_correction'),
    path('policy/', views.attendance_policy_view, name='attendance_policy'),

    # Reporting & Export
    path('reports/export/', views.export_attendance_report, name='export_report'),
]
