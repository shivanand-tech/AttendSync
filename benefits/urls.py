from django.urls import path
from . import views

app_name = 'benefits'

urlpatterns = [
    # Student
    path('student/', views.student_ticket_list, name='student_ticket_list'),
    path('apply/', views.ticket_apply, name='ticket_apply'),
    path('create/', views.ticket_apply, name='ticket_create'),
    path('ticket/<uuid:ticket_id>/', views.ticket_detail, name='ticket_detail'),
    path('ticket/<uuid:ticket_id>/clarification/', views.ticket_clarification_submit, name='ticket_clarification_submit'),
    path('ticket/<uuid:ticket_id>/appeal/', views.ticket_appeal_submit, name='ticket_appeal_submit'),
    path('document/<uuid:document_id>/download/', views.ticket_document_download, name='ticket_document_download'),

    # Lecturer
    path('lecturer/', views.lecturer_ticket_list, name='lecturer_ticket_list'),
    path('lecturer/review/<uuid:ticket_id>/', views.lecturer_ticket_review, name='lecturer_ticket_review'),

    # HOD
    path('hod/', views.hod_ticket_list, name='hod_ticket_list'),
    path('hod/review/<uuid:ticket_id>/', views.hod_ticket_review, name='hod_ticket_review'),

    # Category Configuration
    path('categories/', views.category_list, name='category_list'),
    path('categories/new/', views.category_create, name='category_create'),
    path('categories/<int:category_id>/edit/', views.category_edit, name='category_edit'),

    # Phase 9: Extensions, Exceptions, Appeals & Task Hub
    path('ticket/<uuid:ticket_id>/request-extension/', views.ticket_request_extension, name='ticket_request_extension'),
    path('extension/<uuid:extension_id>/review/', views.review_deadline_extension_view, name='extension_review'),
    path('exception/<uuid:exception_id>/review/', views.review_medical_exception_view, name='exception_review'),
    path('appeal/<uuid:appeal_id>/review/', views.review_ticket_appeal_view, name='appeal_review'),
    path('tasks/', views.reviewer_tasks_view, name='reviewer_tasks'),
    path('holidays/', views.holiday_calendar_view, name='holiday_calendar'),
    path('holidays/new/', views.holiday_create_view, name='holiday_create'),
]
