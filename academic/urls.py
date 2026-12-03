from django.urls import path
from . import views

app_name = 'academic'

urlpatterns = [
    # Students
    path('students/', views.student_list_view, name='student_list'),
    path('students/create/', views.student_create_view, name='student_create'),
    path('students/<int:pk>/', views.student_detail_view, name='student_detail'),
    path('students/<int:pk>/edit/', views.student_edit_view, name='student_edit'),
    path('students/<int:pk>/approve/', views.student_approve_view, name='student_approve'),
    path('students/<int:pk>/reject/', views.student_reject_view, name='student_reject'),
    path('students/<int:pk>/toggle-active/', views.student_toggle_active_view, name='student_toggle_active'),
    path('my-profile/', views.my_student_profile_view, name='my_profile'),

    # Lecturers
    path('lecturers/', views.lecturer_list_view, name='lecturer_list'),
    path('lecturers/create/', views.lecturer_create_view, name='lecturer_create'),
    path('lecturers/<int:pk>/', views.lecturer_detail_view, name='lecturer_detail'),
    path('lecturers/<int:pk>/edit/', views.lecturer_edit_view, name='lecturer_edit'),
    path('lecturers/<int:pk>/toggle-active/', views.lecturer_toggle_active_view, name='lecturer_toggle_active'),
    path('my-assignments/', views.my_lecturer_assignments_view, name='my_assignments'),

    # Subjects
    path('subjects/', views.subject_list_view, name='subject_list'),
    path('subjects/create/', views.subject_create_view, name='subject_create'),
    path('subjects/<int:pk>/edit/', views.subject_edit_view, name='subject_edit'),
    path('subjects/<int:pk>/toggle-active/', views.subject_toggle_active_view, name='subject_toggle_active'),

    # Class Sections
    path('sections/', views.section_list_view, name='section_list'),
    path('sections/create/', views.section_create_view, name='section_create'),
    path('sections/<int:pk>/', views.section_detail_view, name='section_detail'),
    path('sections/<int:pk>/edit/', views.section_edit_view, name='section_edit'),

    # Subject Assignments
    path('assignments/', views.assignment_list_view, name='assignment_list'),
    path('assignments/create/', views.assignment_create_view, name='assignment_create'),
    path('assignments/<int:pk>/toggle-active/', views.assignment_toggle_active_view, name='assignment_toggle_active'),

    # Bulk Import
    path('import/', views.bulk_import_view, name='bulk_import'),
    path('import/template/<str:template_type>/', views.bulk_import_template_download, name='bulk_import_template'),
    path('import/preview/', views.bulk_import_preview_view, name='bulk_import_preview'),
    path('import/commit/', views.bulk_import_commit_view, name='bulk_import_commit'),
]
