"""
AttendSync Reporting & Analytics Views
"""

from datetime import datetime
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone

from accounts.models import UserRole
from accounts.permissions import is_hod_equivalent
from core.models import Department
from core.services import get_client_ip, log_audit
from academic.models import ClassSection, LecturerProfile, StudentProfile, Subject
from benefits.models import BenefitCategory
from events.models import Event
from .models import ReportFormat, ReportLog, ReportType
from .services.analytics_service import AnalyticsService
from .services.report_generator import ReportGenerator


ROLE_ALLOWED_REPORTS = {
    UserRole.STUDENT: [
        ReportType.STUDENT_ATTENDANCE,
    ],
    UserRole.LECTURER: [
        ReportType.STUDENT_ATTENDANCE,
        ReportType.SUBJECT_ATTENDANCE,
        ReportType.SECTION_ATTENDANCE,
        ReportType.LOW_ATTENDANCE,
    ],
    UserRole.EVENT_COORDINATOR: [
        ReportType.EVENT_PARTICIPATION,
    ],
    UserRole.HOD: [
        ReportType.STUDENT_ATTENDANCE,
        ReportType.DEPARTMENT_ATTENDANCE,
        ReportType.SUBJECT_ATTENDANCE,
        ReportType.SECTION_ATTENDANCE,
        ReportType.SEMESTER_ATTENDANCE,
        ReportType.LOW_ATTENDANCE,
        ReportType.BENEFIT_APPLICATIONS,
        ReportType.EVENT_PARTICIPATION,
        ReportType.MEDICAL_APPLICATION_STATUS,
        ReportType.APPROVAL_HISTORY,
        ReportType.TICKET_DEADLINE,
    ],
    UserRole.UG_COORDINATOR: [
        ReportType.STUDENT_ATTENDANCE,
        ReportType.DEPARTMENT_ATTENDANCE,
        ReportType.SUBJECT_ATTENDANCE,
        ReportType.SECTION_ATTENDANCE,
        ReportType.SEMESTER_ATTENDANCE,
        ReportType.LOW_ATTENDANCE,
        ReportType.BENEFIT_APPLICATIONS,
        ReportType.EVENT_PARTICIPATION,
        ReportType.MEDICAL_APPLICATION_STATUS,
        ReportType.APPROVAL_HISTORY,
        ReportType.TICKET_DEADLINE,
    ],
    UserRole.ADMIN: [
        ReportType.STUDENT_ATTENDANCE,
        ReportType.SUBJECT_ATTENDANCE,
        ReportType.SECTION_ATTENDANCE,
        ReportType.SEMESTER_ATTENDANCE,
        ReportType.DEPARTMENT_ATTENDANCE,
        ReportType.LOW_ATTENDANCE,
        ReportType.BENEFIT_APPLICATIONS,
        ReportType.EVENT_PARTICIPATION,
        ReportType.MEDICAL_APPLICATION_STATUS,
        ReportType.APPROVAL_HISTORY,
        ReportType.TICKET_DEADLINE,
        ReportType.AUDIT_REPORT,
    ],
}


def _check_report_permission(user, report_type, filters):
    """
    Validates report permissions according to institutional RBAC.
    """
    allowed_types = ROLE_ALLOWED_REPORTS.get(user.role, [])
    if report_type not in allowed_types and not user.is_administrator:
        raise PermissionDenied(f"Your role ({user.role}) is not authorized to generate {report_type}.")

    # Student can only access own profile
    if user.role == UserRole.STUDENT:
        student_profile = StudentProfile.objects.filter(user=user).first()
        if not student_profile:
            raise PermissionDenied("No enrolled academic profile found for current student.")
        filters['student_id'] = student_profile.id

    # Lecturer can only access assigned subjects and students in assigned classes
    elif user.role == UserRole.LECTURER:
        lecturer_profile = LecturerProfile.objects.filter(user=user).first()
        if not lecturer_profile:
            raise PermissionDenied("No faculty profile found.")
        from academic.models import SubjectAssignment
        # If subject_id passed, confirm assignment
        sub_id = filters.get('subject_id')
        if sub_id:
            if not SubjectAssignment.objects.filter(lecturer=lecturer_profile, subject_id=sub_id, is_active=True).exists():
                raise PermissionDenied("You can only export reports for subjects assigned to you.")
        # If student_id passed, confirm student is in an assigned class section
        stu_id = filters.get('student_id')
        if report_type == ReportType.STUDENT_ATTENDANCE:
            if not stu_id:
                raise PermissionDenied("Please specify a student in your assigned classes.")
            stu = StudentProfile.objects.filter(id=stu_id).first()
            if not stu or not stu.class_section_id or not SubjectAssignment.objects.filter(
                lecturer=lecturer_profile, class_section_id=stu.class_section_id, is_active=True
            ).exists():
                raise PermissionDenied("You can only export attendance reports for students in your assigned classes.")

    # HOD / UG Coordinator can only access own department
    elif is_hod_equivalent(user):
        if not user.department:
            raise PermissionDenied("HOD must be assigned to an academic department.")
        filters['department_id'] = user.department.id
        stu_id = filters.get('student_id')
        if stu_id:
            stu = StudentProfile.objects.filter(id=stu_id).select_related('department').first()
            if not stu or stu.department_id != user.department_id:
                raise PermissionDenied("You can only export attendance reports for students within your assigned department.")


@login_required
def report_hub_view(request):
    """
    Interactive Report Hub:
    Displays available report generators, configurable filters (Semester, Section, Subject, Format),
    and recent export history for authorized users.
    """
    user = request.user
    allowed_types = ROLE_ALLOWED_REPORTS.get(user.role, [])

    # Filter choices based on role
    dept = user.department if user.department else Department.objects.first()
    subjects = Subject.objects.filter(department=dept, is_active=True).order_by('code') if dept else []
    sections = ClassSection.objects.filter(department=dept, is_active=True).order_by('semester', 'section') if dept else []
    categories = BenefitCategory.objects.all().order_by('name')
    events = Event.objects.all().order_by('-start_date')[:20]

    # Recent export log
    if user.is_administrator:
        recent_exports = ReportLog.objects.select_related('generated_by', 'department').order_by('-generated_at')[:10]
    else:
        recent_exports = ReportLog.objects.filter(generated_by=user).select_related('department').order_by('-generated_at')[:10]

    context = {
        'allowed_types': allowed_types,
        'report_type_choices': [(rt, dict(ReportType.choices).get(rt, rt)) for rt in allowed_types],
        'format_choices': ReportFormat.choices,
        'department': dept,
        'subjects': subjects,
        'sections': sections,
        'categories': categories,
        'events': events,
        'recent_exports': recent_exports,
    }
    return render(request, 'reports/report_hub.html', context)


@login_required
def export_report_view(request):
    """
    Dispatches report generation to ReportGenerator and delivers PDF, Excel (XLSX), or CSV file.
    Logs each export into ReportLog and AuditLog.
    """
    report_type = request.GET.get('report_type', ReportType.STUDENT_ATTENDANCE if request.user.role == UserRole.STUDENT else ReportType.DEPARTMENT_ATTENDANCE)
    report_format = request.GET.get('format', ReportFormat.PDF).upper()

    filters = {
        'student_id': request.GET.get('student_id'),
        'subject_id': request.GET.get('subject_id'),
        'semester': request.GET.get('semester'),
        'section_id': request.GET.get('section_id'),
        'category_id': request.GET.get('category_id'),
        'event_id': request.GET.get('event_id'),
        'threshold': request.GET.get('threshold', 85.0),
        'department_id': request.GET.get('department_id'),
    }
    # Clean empty values
    filters = {k: v for k, v in filters.items() if v}

    _check_report_permission(request.user, report_type, filters)

    title, metadata, headers, rows = ReportGenerator.get_report_data(report_type, request.user, filters)

    timestamp_slug = timezone.now().strftime('%Y%m%d_%H%M%S')
    clean_type = report_type.lower()

    if report_format == ReportFormat.EXCEL or report_format == 'XLSX':
        file_bytes = ReportGenerator.export_excel(title, metadata, headers, rows)
        content_type = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        filename = f"attendsync_{clean_type}_{timestamp_slug}.xlsx"
    elif report_format == ReportFormat.CSV:
        file_bytes = ReportGenerator.export_csv(title, metadata, headers, rows)
        content_type = 'text/csv'
        filename = f"attendsync_{clean_type}_{timestamp_slug}.csv"
    else:
        file_bytes = ReportGenerator.export_pdf(title, metadata, headers, rows)
        content_type = 'application/pdf'
        filename = f"attendsync_{clean_type}_{timestamp_slug}.pdf"

    # Audit logging
    client_ip = get_client_ip(request)
    dept = request.user.department
    try:
        ReportLog.objects.create(
            report_type=report_type,
            report_format=report_format,
            generated_by=request.user,
            department=dept,
            parameters=filters,
            row_count=len(rows),
            ip_address=client_ip,
        )
    except Exception:
        pass

    log_audit(
        action=f"REPORT_EXPORT_{report_type}",
        request=request,
        user=request.user,
        target_model="ReportLog",
        reason=f"Exported {report_type} in {report_format} format ({len(rows)} rows)",
    )

    response = HttpResponse(file_bytes, content_type=content_type)
    response['Content-Disposition'] = f'attachment; filename="{filename}"'
    return response


@login_required
def analytics_api_view(request):
    """
    JSON API for real-time chart datasets and dynamic dashboard filtering.
    """
    scope = request.GET.get('scope', 'user')
    user = request.user

    if scope == 'student' or user.role == UserRole.STUDENT:
        student_profile = StudentProfile.objects.filter(user=user).first()
        data = AnalyticsService.get_student_analytics(student_profile)
        overall = data.get('overall', {})
        return JsonResponse({
            'overall_percentage': data.get('overall_percentage', 0.0),
            'total_conducted': overall.get('total_conducted', 0),
            'physical_present': overall.get('physical_present', 0),
            'approved_od': overall.get('approved_od', 0),
            'excused_medical': overall.get('excused_medical', 0),
            'is_shortage': overall.get('is_shortage', False),
            'classes_needed': overall.get('classes_needed', 0),
            'monthly_trend': data.get('monthly_trend', {}),
            'subject_comparison': data.get('subject_comparison', {}),
        })
    elif scope == 'lecturer' or user.role == UserRole.LECTURER:
        lecturer_profile = LecturerProfile.objects.filter(user=user).first()
        data = AnalyticsService.get_lecturer_analytics(lecturer_profile)
        serializable_stats = [
            {k: v for k, v in item.items() if k != 'assignment'}
            for item in data.get('subject_stats', [])
        ]
        return JsonResponse({
            'subject_stats': serializable_stats,
            'pending_workload': data.get('pending_workload', {}),
        })
    elif scope == 'hod' or is_hod_equivalent(user):
        if not user.department:
            return JsonResponse({'error': 'No departmental assignment'}, status=400)
        filters = {
            'semester': request.GET.get('semester'),
            'section': request.GET.get('section'),
            'subject': request.GET.get('subject'),
        }
        filters = {k: v for k, v in filters.items() if v}
        data = AnalyticsService.get_hod_analytics(user.department, filters)
        # Convert model objects for JSON serialization
        data_serializable = {
            'min_pct': data['min_pct'],
            'total_students': data['total_students'],
            'dept_avg_pct': data['dept_avg_pct'],
            'distribution': {
                'safe_count': data['distribution']['safe_count'],
                'shortage_count': data['distribution']['shortage_count'],
                'critical_count': data['distribution']['critical_count'],
            },
            'charts': data['charts'],
            'approvals_counts': {
                'corrections': data['approvals_hub']['corrections_count'],
                'medical_tickets': data['approvals_hub']['medical_tickets_count'],
                'event_tickets': data['approvals_hub']['event_tickets_count'],
                'exception_tickets': data['approvals_hub']['exception_tickets_count'],
                'uncertified_batches': data['approvals_hub']['uncertified_batches_count'],
                'anomaly_flags': data['approvals_hub']['anomaly_flags_count'],
                'overdue_count': data['approvals_hub']['overdue_count'],
                'total_pending': data['approvals_hub']['total_pending'],
            }
        }
        return JsonResponse(data_serializable)
    elif scope == 'admin' or user.is_administrator:
        data = AnalyticsService.get_admin_analytics()
        data_serializable = {
            'total_users': data['total_users'],
            'active_users': data['active_users'],
            'inactive_users': data['inactive_users'],
            'role_counts': data['role_counts'],
            'departments_count': data['departments_count'],
            'department_comparison': data['department_comparison'],
            'system_metrics': data['system_metrics'],
        }
        return JsonResponse(data_serializable)
    elif scope == 'coordinator' or user.role == UserRole.EVENT_COORDINATOR:
        data = AnalyticsService.get_coordinator_analytics(user)
        data_serializable = {
            'total_events': data['total_events'],
            'active_events': data['active_events'],
            'completed_events': data['completed_events'],
            'total_batches': data['total_batches'],
            'uncertified_count': data['uncertified_count'],
            'metrics': data['metrics'],
        }
        return JsonResponse(data_serializable)
    else:
        return JsonResponse({'error': 'Unauthorized analytics scope'}, status=403)

    return JsonResponse(data)
