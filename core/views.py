from collections import defaultdict
from datetime import date, datetime
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.shortcuts import redirect, render
from django.utils import timezone

from accounts.models import User, UserRole
from accounts.permissions import (
    admin_required,
    coordinator_required,
    get_dashboard_url_for_user,
    hod_required,
    lecturer_required,
    student_required,
)
from academic.models import (
    ClassSection,
    LecturerProfile,
    StudentProfile,
    Subject,
    SubjectAssignment,
)
from attendance.models import (
    AdjustmentStatus,
    AttendanceCorrectionRequest,
    AttendancePolicy,
    AttendanceRecord,
    ClassSession,
    CorrectionStatus,
    PhysicalAttendance,
    SessionStatus,
)
from attendance.services.calculator import AttendanceCalculatorService
from benefits.models import BenefitCategory, BenefitTicket, TicketStatus
from events.models import Event, EventImportBatch, EventParticipant
from medical.models import HumanVerificationStatus, MedicalDocument
from integrity.models import (
    DocumentAnomalyReport,
    OfficialAccreditationCertificate,
    RiskVerificationStatus,
)
from reports.services.analytics_service import AnalyticsService
from .models import AuditLog, Department


def dashboard_router(request):
    """
    Entry point after authentication to route each user to their role-specific dashboard.
    """
    if not request.user.is_authenticated:
        return redirect('accounts:login')
    return redirect(get_dashboard_url_for_user(request.user))


@student_required
def student_dashboard(request):
    """
    Student Dashboard backed by actual database records and centralized analytics.
    Features:
    - Overall attendance percentage and 85% compliance threshold
    - Attended, missed, OD benefit, and medical benefit counts separated
    - Subject-wise attendance details
    - Attendance trend (monthly progression)
    - Shortage warnings and recovery projection (classes needed)
    - Future prediction & inline What-If calculator baseline
    - Recent benefit tickets with deadline indicators
    - Approved official accreditation certificates with download links
    - Notifications hub (shortage alerts, clarification requests, upcoming deadlines)
    - Strict privacy: student can only view their own data
    """
    student_user = request.user
    student_profile = StudentProfile.objects.select_related(
        'department', 'class_section'
    ).filter(user=student_user).first()

    if student_profile:
        department = student_profile.department
        policy = AttendanceCalculatorService.get_effective_policy(department)
        overall = AttendanceCalculatorService.calculate_overall_attendance(student_profile, policy)
        analytics = AnalyticsService.get_student_analytics(student_profile)

        # Recent tickets
        recent_tickets = list(BenefitTicket.objects.filter(
            student=student_profile
        ).select_related('category').order_by('-created_at')[:6])

        from benefits.services.deadline_service import get_deadline_dossier
        from notifications.models import Notification
        now = timezone.now()
        ticket_notifications = []
        for t in recent_tickets:
            t.dossier = get_deadline_dossier(t)
            if t.status == TicketStatus.NEED_CLARIFICATION:
                ticket_notifications.append({
                    'type': 'warning',
                    'title': f"Clarification Requested on {t.ticket_number}",
                    'message': "Reviewer has requested additional details or supporting documents.",
                    'link_ticket': t.ticket_number,
                })
            elif t.dossier['is_overdue']:
                ticket_notifications.append({
                    'type': 'danger',
                    'title': f"Application Overdue: {t.ticket_number}",
                    'message': f"Submission deadline expired on {t.dossier['effective_deadline'].strftime('%d %b %Y')}.",
                    'link_ticket': t.ticket_number,
                })
            elif t.dossier['urgency'] in ['WARNING_48H', 'EXPIRING_TODAY']:
                ticket_notifications.append({
                    'type': 'warning',
                    'title': f"Deadline Alert: {t.ticket_number}",
                    'message': f"Submission deadline expires soon ({t.dossier['status_label']}).",
                    'link_ticket': t.ticket_number,
                })

        # Include unread centralized in-app notifications
        recent_alerts = Notification.objects.filter(user=student_user, is_read=False)[:4]
        for alert in recent_alerts:
            ticket_notifications.append({
                'type': 'danger' if alert.priority in ['HIGH', 'URGENT'] else 'info',
                'title': alert.title,
                'message': alert.message,
                'link_ticket': alert.related_id,
            })

        # Official certificates
        certificates = OfficialAccreditationCertificate.objects.filter(
            student=student_profile, status='VALID', is_latest=True
        ).select_related('ticket').order_by('-issue_timestamp')[:5]

        # Approved benefit tickets count
        approved_benefits_count = BenefitTicket.objects.filter(
            student=student_profile,
            status__in=[TicketStatus.APPROVED, TicketStatus.ATTENDANCE_UPDATED, TicketStatus.CLOSED]
        ).count()

        context = {
            'student': student_user,
            'student_profile': student_profile,
            'department': department,
            'overall': overall,
            'attendance_percentage': overall['effective_percentage'],
            'min_attendance_rule': overall['min_attendance_requirement'],
            'healthy_threshold': float(policy.healthy_threshold),
            'effective_present': overall.get('effective_present', overall['physical_present']),
            'effective_conducted': overall.get('effective_conducted', overall['total_conducted']),
            'total_classes': overall['total_conducted'],
            'total_attended': overall['physical_present'],
            'total_missed': overall['physical_absent'],
            'approved_od': overall['approved_od'],
            'excused_medical': overall['excused_medical'],
            'safe_margin': overall['safe_bunk_margin'],
            'safe_margin_text': overall['projection_notes'],
            'classes_needed': overall.get('classes_needed', 0),
            'subject_attendance': overall['subject_details'],
            'is_shortage': overall['is_shortage'],
            'status_band': overall['status_band'],
            'has_data': overall['has_data'],
            'has_profile': True,
            'is_demo_data': False,
            # Phase 8 Enhanced Features
            'monthly_trend': analytics['monthly_trend'],
            'subject_chart': analytics['subject_comparison'],
            'recent_tickets': recent_tickets,
            'ticket_notifications': ticket_notifications,
            'certificates': certificates,
            'approved_benefits_count': approved_benefits_count,
        }
    else:
        empty_overall = {
            'total_conducted': 0,
            'total_classes': 0,
            'physical_present': 0,
            'total_attended': 0,
            'physical_absent': 0,
            'total_missed': 0,
            'approved_od': 0,
            'excused_medical': 0,
            'effective_percentage': 0.0,
            'physical_percentage': 0.0,
            'safe_bunk_margin': 0,
            'classes_needed': 0,
            'is_shortage': False,
            'shortage_deficit': 0.0,
            'projection_notes': "Academic profile pending configuration.",
            'subject_details': [],
            'has_data': False,
        }
        context = {
            'student': student_user,
            'student_profile': None,
            'department': student_user.department,
            'overall': empty_overall,
            'attendance_percentage': 0.0,
            'min_attendance_rule': 85.0,
            'healthy_threshold': 90.0,
            'effective_present': 0,
            'effective_conducted': 0,
            'total_classes': 0,
            'total_attended': 0,
            'total_missed': 0,
            'approved_od': 0,
            'excused_medical': 0,
            'safe_margin': 0,
            'safe_margin_text': "Academic profile pending configuration.",
            'classes_needed': 0,
            'subject_attendance': [],
            'is_shortage': False,
            'status_band': 'Pending Enrolment',
            'has_data': False,
            'has_profile': False,
            'is_demo_data': False,
            'monthly_trend': {'labels': [], 'data': []},
            'subject_chart': {'labels': [], 'attended': [], 'missed': [], 'od': [], 'medical': []},
            'recent_tickets': [],
            'ticket_notifications': [],
            'certificates': [],
            'approved_benefits_count': 0,
        }
    return render(request, 'dashboards/student.html', context)


@lecturer_required
def lecturer_dashboard(request):
    """
    Lecturer Dashboard backed by real database records:
    - Assigned subjects and sections
    - Today's timetable with one-click attendance entry and completion status
    - Low-attendance student tracker for assigned cohorts (<85% and <75%)
    - Attendance history and conducted session logs
    - Pending assigned ticket verifications & department medical document reviews
    - Attendance correction requests tracker
    - Real-time subject statistics
    - Scoped strictly to assigned subjects and students
    """
    lecturer_user = request.user
    lecturer_prof = LecturerProfile.objects.select_related('department').filter(user=lecturer_user).first()

    today = timezone.now().date()
    if lecturer_prof:
        analytics = AnalyticsService.get_lecturer_analytics(lecturer_prof)
        assignments = SubjectAssignment.objects.filter(
            lecturer=lecturer_prof, is_active=True
        ).select_related('subject', 'class_section')

        today_sessions = ClassSession.objects.filter(
            lecturer=lecturer_prof, date=today
        ).select_related('subject', 'class_section').order_by('period_number')

        recent_sessions = ClassSession.objects.filter(
            lecturer=lecturer_prof
        ).select_related('subject', 'class_section').order_by('-date', '-period_number')[:10]

        pending_corrections = AttendanceCorrectionRequest.objects.filter(
            requested_by=lecturer_user, status=CorrectionStatus.PENDING
        ).select_related('session__subject', 'student')

        # Assigned benefit reviews (Phase 4 tickets)
        assigned_tickets = BenefitTicket.objects.filter(
            assigned_lecturer=lecturer_user,
            status=TicketStatus.LECTURER_VERIFICATION,
        ).select_related('student', 'category')

        # Department medical reviews awaiting verification
        pending_medical_docs = MedicalDocument.objects.filter(
            student__department=lecturer_prof.department,
            human_verification_status=HumanVerificationStatus.UNREVIEWED,
        ).select_related('student', 'ticket')[:5]

        # Low attendance students across assigned cohorts
        section_ids = assignments.values_list('class_section_id', flat=True).distinct()
        students_query = StudentProfile.objects.filter(
            class_section_id__in=section_ids, is_active=True
        ).select_related('class_section')

        policy = AttendanceCalculatorService.get_effective_policy(lecturer_prof.department)
        low_att_students = []
        for stu in students_query:
            calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)
            if calc['is_shortage']:
                low_att_students.append({
                    'student': stu,
                    'calc': calc,
                    'is_critical': calc['effective_percentage'] < 75.0,
                })

        context = {
            'lecturer': lecturer_user,
            'lecturer_profile': lecturer_prof,
            'department': lecturer_prof.department,
            'assignments': assignments,
            'subject_stats': analytics['subject_stats'],
            'today_sessions': today_sessions,
            'recent_sessions': recent_sessions,
            'pending_verifications_count': pending_corrections.count() + assigned_tickets.count() + pending_medical_docs.count(),
            'pending_corrections': pending_corrections,
            'assigned_tickets': assigned_tickets,
            'pending_medical_docs': pending_medical_docs,
            'low_att_students': low_att_students[:15],
            'low_att_count': len(low_att_students),
            'enrolled_students_count': students_query.count(),
            'has_profile': True,
            'is_demo_data': False,
        }
    else:
        context = {
            'lecturer': lecturer_user,
            'lecturer_profile': None,
            'department': lecturer_user.department,
            'assignments': [],
            'subject_stats': [],
            'today_sessions': [],
            'recent_sessions': [],
            'pending_verifications_count': 0,
            'pending_corrections': [],
            'assigned_tickets': [],
            'pending_medical_docs': [],
            'low_att_students': [],
            'low_att_count': 0,
            'enrolled_students_count': 0,
            'has_profile': False,
            'is_demo_data': False,
        }
    return render(request, 'dashboards/lecturer.html', context)


@hod_required
def hod_dashboard(request):
    """
    Head of Department (HOD) Command Center:
    - Department-wide attendance statistics & distribution (>=85%, 75-84%, <75%)
    - Dynamic multi-parameter filtering: Academic Year, Semester, Section, Subject, Date Range
    - Subject-wise and section-wise attendance analytics
    - Centralized Pending Approvals Hub:
      * Attendance corrections
      * Medical benefit tickets
      * Event benefit tickets
      * Overdue tickets & exception reviews
      * Uncertified event participant imports
      * Document anomaly / fraud review flags
    - Recent departmental audit activities
    - Live Chart.js datasets backed by actual database records
    """
    hod_user = request.user
    department = hod_user.department

    if department:
        # Extract filters from GET
        filters = {
            'semester': request.GET.get('semester'),
            'section': request.GET.get('section'),
            'subject': request.GET.get('subject'),
            'academic_year': request.GET.get('academic_year'),
            'date_from': request.GET.get('date_from'),
            'date_to': request.GET.get('date_to'),
        }
        filters = {k: v for k, v in filters.items() if v}

        analytics = AnalyticsService.get_hod_analytics(department, filters)

        # Filter option dropdowns
        sections = ClassSection.objects.filter(department=department, is_active=True).order_by('semester', 'section')
        subjects = Subject.objects.filter(department=department, is_active=True).order_by('code')
        faculty_count = LecturerProfile.objects.filter(department=department, is_active=True).count()

        context = {
            'hod': hod_user,
            'department': department,
            'policy': analytics['policy'],
            'min_pct': analytics['min_pct'],
            'dept_avg_pct': analytics['dept_avg_pct'],
            'total_students_monitored': analytics['total_students'],
            'faculty_count': faculty_count,
            'distribution': analytics['distribution'],
            'charts': analytics['charts'],
            'approvals_hub': analytics['approvals_hub'],
            'recent_audits': analytics['recent_audits'],
            'filters': filters,
            'sections': sections,
            'subjects': subjects,
            'is_demo_data': False,
        }
    else:
        context = {
            'hod': hod_user,
            'department': None,
            'dept_avg_pct': 0.0,
            'total_students_monitored': 0,
            'faculty_count': 0,
            'distribution': {'safe_count': 0, 'shortage_count': 0, 'critical_count': 0, 'safe_students': [], 'shortage_students': [], 'critical_students': []},
            'charts': {'distribution': {'labels': [], 'data': []}, 'sections': {'labels': [], 'data': []}, 'subjects': {'labels': [], 'data': []}, 'semesters': {'labels': [], 'data': []}, 'monthly_trend': {'labels': [], 'data': []}, 'categories': {'labels': [], 'data': []}, 'ticket_status': {}},
            'approvals_hub': {'corrections': [], 'corrections_count': 0, 'medical_tickets': [], 'medical_tickets_count': 0, 'event_tickets': [], 'event_tickets_count': 0, 'exception_tickets': [], 'exception_tickets_count': 0, 'uncertified_batches': [], 'uncertified_batches_count': 0, 'anomaly_flags': [], 'anomaly_flags_count': 0, 'overdue_count': 0, 'total_pending': 0},
            'recent_audits': [],
            'filters': {},
            'sections': [],
            'subjects': [],
            'is_demo_data': False,
        }
    return render(request, 'dashboards/hod.html', context)


@coordinator_required
def coordinator_dashboard(request):
    """
    Event Coordinator Dashboard:
    - Real database records from Events, Import Batches, and Participant Rosters
    - Import status metrics (total rows, matched, unmatched, duplicates)
    - Batches pending certification with one-click certification links
    - Event benefit tickets linked to college events
    - Participant verification history
    """
    coordinator = request.user
    analytics = AnalyticsService.get_coordinator_analytics(coordinator)

    context = {
        'coordinator': coordinator,
        'events': analytics['events'],
        'total_events': analytics['total_events'],
        'active_events': analytics['active_events'],
        'completed_events': analytics['completed_events'],
        'batches': analytics['batches'],
        'total_batches': analytics['total_batches'],
        'uncertified_batches': analytics['uncertified_batches'],
        'uncertified_count': analytics['uncertified_count'],
        'metrics': analytics['metrics'],
        'recent_tickets': analytics['recent_tickets'],
        'is_demo_data': False,
    }
    return render(request, 'dashboards/event_coordinator.html', context)


@admin_required
def admin_dashboard(request):
    """
    System Administrator Executive Dashboard:
    - User metrics (students, lecturers, HODs, coordinators, admins; active vs inactive)
    - Cross-department attendance & student comparison analytics
    - Security and authentication events audit log
    - System integrity and throughput metrics (sessions, tickets, certificates, anomaly flags)
    - Centralized configuration overview
    """
    analytics = AnalyticsService.get_admin_analytics()

    context = {
        'total_users': analytics['total_users'],
        'active_users': analytics['active_users'],
        'inactive_users': analytics['inactive_users'],
        'role_counts': analytics['role_counts'],
        'dept_count': analytics['departments_count'],
        'department_comparison': analytics['department_comparison'],
        'system_metrics': analytics['system_metrics'],
        'recent_audits': analytics['recent_audits'],
        'security_events': analytics['security_events'],
        'is_demo_data': False,
    }
    return render(request, 'dashboards/admin.html', context)


# Custom Error Handlers
def health_check_view(request):
    """
    Lightweight health check endpoint for load balancers and container orchestrators.
    Verifies database connectivity and returns operational diagnostics.
    """
    import time
    from django.conf import settings
    from django.db import connection
    from django.http import JsonResponse
    
    db_status = "healthy"
    db_latency_ms = None
    t0 = time.time()
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
            cursor.fetchone()
        db_latency_ms = round((time.time() - t0) * 1000, 2)
    except Exception as e:
        db_status = f"unhealthy: {str(e)}"
        return JsonResponse({
            'status': 'error',
            'database': db_status,
            'timestamp': timezone.now().isoformat(),
        }, status=503)

    return JsonResponse({
        'status': 'ok',
        'database': db_status,
        'db_latency_ms': db_latency_ms,
        'environment': 'production' if not settings.DEBUG else 'development',
        'timestamp': timezone.now().isoformat(),
        'system': 'AttendSync',
        'version': '1.0.0',
    }, status=200)


def custom_403_view(request, exception=None):
    return render(request, 'errors/403.html', {'message': str(exception) if exception else None}, status=403)


def custom_404_view(request, exception=None):
    return render(request, 'errors/404.html', status=404)


def custom_500_view(request):
    return render(request, 'errors/500.html', status=500)
