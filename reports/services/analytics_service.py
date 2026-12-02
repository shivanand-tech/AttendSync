"""
AttendSync Analytics Service
Computes real database-backed metrics, aggregations, and Chart.js datasets
for Student, Lecturer, HOD, Coordinator, and Administrator dashboards.
"""

from collections import defaultdict
from datetime import date, datetime, timedelta
from django.db.models import Avg, Count, Q
from django.utils import timezone

from accounts.models import User, UserRole
from core.models import AuditLog, Department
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
)
from attendance.services.calculator import AttendanceCalculatorService
from benefits.models import BenefitCategory, BenefitCategoryType, BenefitTicket, TicketStatus
from events.models import Event, EventImportBatch, EventParticipant
from medical.models import HumanVerificationStatus, MedicalDocument
from integrity.models import (
    DocumentAnomalyReport,
    OfficialAccreditationCertificate,
    RiskVerificationStatus,
)


class AnalyticsService:

    @staticmethod
    def get_student_analytics(student_profile):
        """
        Calculates student-specific analytics:
        - Monthly attendance progression
        - Subject comparison (attended vs missed vs benefits)
        - What-if projection baseline
        - Compliance margin
        """
        if not student_profile:
            return {
                'monthly_trend': {'labels': [], 'datasets': []},
                'subject_comparison': {'labels': [], 'attended': [], 'missed': [], 'od': [], 'medical': []},
                'overall_percentage': 0.0,
                'min_requirement': 85.0,
            }

        department = student_profile.department
        policy = AttendanceCalculatorService.get_effective_policy(department)
        overall = AttendanceCalculatorService.calculate_overall_attendance(student_profile, policy)

        # 1. Monthly trend from actual attendance records
        records = (
            AttendanceRecord.objects.filter(student=student_profile)
            .select_related('session')
            .order_by('session__date')
        )

        month_buckets = defaultdict(lambda: {'conducted': 0, 'present': 0, 'od': 0, 'medical': 0})
        for r in records:
            m_key = r.session.date.strftime('%b %Y')
            month_buckets[m_key]['conducted'] += 1
            if r.physical_status == PhysicalAttendance.PRESENT:
                month_buckets[m_key]['present'] += 1
            if r.adjustment_status == AdjustmentStatus.APPROVED_OD:
                month_buckets[m_key]['od'] += 1
            elif r.adjustment_status == AdjustmentStatus.EXCUSED_MEDICAL:
                month_buckets[m_key]['medical'] += 1

        trend_labels = list(month_buckets.keys())
        trend_percentages = []
        for m_key in trend_labels:
            b = month_buckets[m_key]
            cond = b['conducted']
            if cond > 0:
                # Based on policy: if credit OD as present
                effective_attended = b['present'] + b['od'] + b['medical']
                pct = round((effective_attended / cond) * 100.0, 1)
            else:
                pct = 100.0
            trend_percentages.append(pct)

        # 2. Subject comparison
        subj_labels = []
        subj_attended = []
        subj_missed = []
        subj_od = []
        subj_medical = []

        for sub in overall.get('subject_details', []):
            subj_labels.append(sub.get('code', sub.get('name', 'Subject')))
            subj_attended.append(sub.get('present', 0))
            subj_missed.append(sub.get('absent', 0))
            subj_od.append(sub.get('od', 0))
            subj_medical.append(sub.get('medical', 0))

        return {
            'overall': overall,
            'monthly_trend': {
                'labels': trend_labels,
                'data': trend_percentages,
            },
            'subject_comparison': {
                'labels': subj_labels,
                'attended': subj_attended,
                'missed': subj_missed,
                'od': subj_od,
                'medical': subj_medical,
            },
            'overall_percentage': overall['effective_percentage'],
            'min_requirement': overall['min_attendance_requirement'],
        }

    @staticmethod
    def get_lecturer_analytics(lecturer_profile):
        """
        Calculates lecturer workload and subject statistics:
        - Conducted sessions per assigned subject
        - Average subject attendance
        - Low attendance student count per subject
        - Today's conducted vs pending sessions
        - Pending reviews & correction requests
        """
        if not lecturer_profile:
            return {
                'assigned_subjects_stats': [],
                'today_sessions': [],
                'pending_workload': {},
            }

        assignments = SubjectAssignment.objects.filter(
            lecturer=lecturer_profile, is_active=True
        ).select_related('subject', 'class_section')

        subject_stats = []
        assigned_section_ids = set()
        for assign in assignments:
            assigned_section_ids.add(assign.class_section_id)
            sessions = ClassSession.objects.filter(
                subject=assign.subject,
                class_section=assign.class_section,
                lecturer=lecturer_profile,
            )
            total_sessions = sessions.count()

            # Student attendance averages in this subject
            students = StudentProfile.objects.filter(
                class_section=assign.class_section, is_active=True
            )
            total_students = students.count()

            low_att_count = 0
            critical_att_count = 0
            student_pcts = []

            policy = AttendanceCalculatorService.get_effective_policy(assign.subject.department)
            for stu in students:
                calc = AttendanceCalculatorService.calculate_subject_attendance(stu, assign.subject, policy)
                pct = calc['effective_percentage']
                student_pcts.append(pct)
                if pct < 75.0:
                    critical_att_count += 1
                elif pct < 85.0:
                    low_att_count += 1

            avg_pct = round(sum(student_pcts) / len(student_pcts), 1) if student_pcts else 100.0

            subject_stats.append({
                'assignment': assign,
                'subject_code': assign.subject.code,
                'subject_name': assign.subject.name,
                'section_label': f"Sem {assign.class_section.semester} - {assign.class_section.section}",
                'total_sessions': total_sessions,
                'total_students': total_students,
                'avg_percentage': avg_pct,
                'shortage_count': low_att_count,
                'critical_count': critical_att_count,
            })

        # Today's sessions
        today = date.today()
        today_sessions = ClassSession.objects.filter(
            lecturer=lecturer_profile,
            date=today,
        ).select_related('subject', 'class_section').order_by('period_number')

        # Pending assigned ticket reviews
        pending_assigned_tickets = BenefitTicket.objects.filter(
            assigned_lecturer=lecturer_profile.user,
            status=TicketStatus.LECTURER_VERIFICATION,
        ).count()

        # Pending medical reviews in department
        pending_medical_reviews = MedicalDocument.objects.filter(
            student__department=lecturer_profile.department,
            human_verification_status=HumanVerificationStatus.UNREVIEWED,
        ).count()

        # Pending correction requests requested by lecturer
        pending_corrections = AttendanceCorrectionRequest.objects.filter(
            requested_by=lecturer_profile.user,
            status=CorrectionStatus.PENDING,
        ).count()

        return {
            'subject_stats': subject_stats,
            'today_sessions': today_sessions,
            'pending_workload': {
                'assigned_tickets': pending_assigned_tickets,
                'medical_reviews': pending_medical_reviews,
                'corrections': pending_corrections,
                'total_pending': pending_assigned_tickets + pending_medical_reviews + pending_corrections,
            },
        }

    @staticmethod
    def get_hod_analytics(department, filters=None):
        """
        Head of Department Comprehensive Analytics Hub:
        - Department-wide attendance statistics & distribution (>=85%, 75-84%, <75%)
        - Dynamic filtering: academic_year, semester, section, subject, date range
        - Subject comparison
        - Section comparison
        - Semester comparison
        - Monthly trend
        - Benefit ticket categories & status distribution
        - Deadline performance
        - Comprehensive Pending Approvals Hub
        """
        filters = filters or {}
        policy = AttendanceCalculatorService.get_effective_policy(department)
        min_pct = float(policy.min_attendance_pct)

        students_query = StudentProfile.objects.filter(department=department, is_active=True).select_related('class_section')

        # Apply cohort filters
        sem_filter = filters.get('semester')
        sec_filter = filters.get('section')
        subj_filter = filters.get('subject')

        if sem_filter:
            students_query = students_query.filter(class_section__semester=sem_filter)
        if sec_filter:
            students_query = students_query.filter(class_section__section=sec_filter)

        students_list = list(students_query)
        total_students = len(students_list)

        # Distribution buckets
        safe_students = []
        shortage_students = []  # 75% to <85%
        critical_students = []  # < 75%
        all_percentages = []

        for stu in students_list:
            if subj_filter:
                subj_obj = Subject.objects.filter(id=subj_filter).first()
                if subj_obj:
                    calc = AttendanceCalculatorService.calculate_subject_attendance(stu, subj_obj, policy)
                else:
                    calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)
            else:
                calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)

            eff_pct = calc['effective_percentage']
            all_percentages.append(eff_pct)

            calc_summary = {
                'student': stu,
                'overall': calc,
                'effective_percentage': eff_pct,
                'classes_needed': calc.get('classes_needed', 0),
                'safe_bunk_margin': calc.get('safe_bunk_margin', 0),
                'status_band': calc.get('status_band', 'Standard'),
            }

            if eff_pct >= min_pct:
                safe_students.append(calc_summary)
            elif eff_pct >= 75.0:
                shortage_students.append(calc_summary)
            else:
                critical_students.append(calc_summary)

        dept_avg_pct = round(sum(all_percentages) / len(all_percentages), 2) if all_percentages else 100.0

        # Section-wise comparison
        sections = ClassSection.objects.filter(department=department, is_active=True).order_by('semester', 'section')
        section_labels = []
        section_avgs = []
        for sec in sections:
            sec_stus = [s for s in students_list if s.class_section_id == sec.id]
            if sec_stus:
                sec_pcts = [AttendanceCalculatorService.calculate_overall_attendance(s, policy)['effective_percentage'] for s in sec_stus]
                sec_avg = round(sum(sec_pcts) / len(sec_pcts), 1)
            else:
                sec_avg = 100.0
            section_labels.append(f"Sem {sec.semester}-{sec.section}")
            section_avgs.append(sec_avg)

        # Subject-wise comparison
        subjects = Subject.objects.filter(department=department, is_active=True).order_by('code')
        subject_labels = []
        subject_avgs = []
        for subj in subjects:
            subj_stus = [s for s in students_list if s.class_section and s.class_section.semester == subj.semester]
            if subj_stus:
                sub_pcts = [AttendanceCalculatorService.calculate_subject_attendance(s, subj, policy)['effective_percentage'] for s in subj_stus]
                sub_avg = round(sum(sub_pcts) / len(sub_pcts), 1) if sub_pcts else 100.0
            else:
                sub_avg = 100.0
            subject_labels.append(subj.code)
            subject_avgs.append(sub_avg)

        # Semester-wise comparison
        semester_labels = ['Sem 1', 'Sem 2', 'Sem 3', 'Sem 4', 'Sem 5', 'Sem 6', 'Sem 7', 'Sem 8']
        semester_avgs = []
        for sem_num in range(1, 9):
            sem_stus = [s for s in students_list if s.class_section and s.class_section.semester == sem_num]
            if sem_stus:
                sem_pcts = [AttendanceCalculatorService.calculate_overall_attendance(s, policy)['effective_percentage'] for s in sem_stus]
                semester_avgs.append(round(sum(sem_pcts) / len(sem_pcts), 1))
            else:
                semester_avgs.append(0.0)

        # Monthly department trend (last 6 months)
        dept_sessions = ClassSession.objects.filter(department=department).order_by('date')
        month_dept_buckets = defaultdict(lambda: {'conducted': 0, 'present': 0})
        records = AttendanceRecord.objects.filter(session__department=department).select_related('session')
        for r in records:
            m_key = r.session.date.strftime('%b %Y')
            month_dept_buckets[m_key]['conducted'] += 1
            if r.physical_status == PhysicalAttendance.PRESENT or r.adjustment_status != AdjustmentStatus.NONE:
                month_dept_buckets[m_key]['present'] += 1

        dept_trend_labels = list(month_dept_buckets.keys())
        dept_trend_data = [
            round((month_dept_buckets[k]['present'] / month_dept_buckets[k]['conducted']) * 100.0, 1)
            if month_dept_buckets[k]['conducted'] > 0 else 100.0
            for k in dept_trend_labels
        ]

        # Benefit categories breakdown
        dept_tickets = BenefitTicket.objects.filter(student__department=department)
        category_counts = (
            dept_tickets.values('category__name')
            .annotate(count=Count('id'))
            .order_by('-count')
        )
        cat_labels = [c['category__name'] or 'Uncategorized' for c in category_counts]
        cat_data = [c['count'] for c in category_counts]

        # Ticket status breakdown
        status_counts = dept_tickets.values('status').annotate(count=Count('id'))
        ticket_status_map = {sc['status']: sc['count'] for sc in status_counts}

        # Deadline performance (Overdue vs On-time)
        now = timezone.now()
        overdue_tickets_count = dept_tickets.filter(
            calculated_deadline__lt=now,
            status__in=[TicketStatus.SUBMITTED, TicketStatus.UNDER_REVIEW, TicketStatus.LECTURER_VERIFICATION, TicketStatus.AWAITING_HOD_APPROVAL]
        ).count()

        # Comprehensive Pending Approvals Hub
        pending_corrections = AttendanceCorrectionRequest.objects.filter(
            session__department=department,
            status=CorrectionStatus.PENDING,
        ).select_related('student', 'session__subject', 'requested_by')

        pending_medical_tickets = dept_tickets.filter(
            status=TicketStatus.AWAITING_HOD_APPROVAL,
            category__category_type__in=[BenefitCategoryType.MEDICAL, BenefitCategoryType.HOSPITALIZATION],
        ).select_related('student', 'category')

        pending_event_tickets = dept_tickets.filter(
            status=TicketStatus.AWAITING_HOD_APPROVAL,
        ).exclude(
            category__category_type__in=[BenefitCategoryType.MEDICAL, BenefitCategoryType.HOSPITALIZATION]
        ).select_related('student', 'category', 'linked_event')

        exception_tickets = dept_tickets.filter(
            status=TicketStatus.EXCEPTION_REVIEW,
        ).select_related('student', 'category')

        uncertified_event_batches = EventImportBatch.objects.filter(
            is_certified=False,
        ).select_related('event', 'uploaded_by')

        anomaly_flags = DocumentAnomalyReport.objects.filter(
            ticket__student__department=department,
            status__in=[RiskVerificationStatus.NEEDS_REVIEW, RiskVerificationStatus.HIGH_PRIORITY_REVIEW],
        ).select_related('ticket', 'ticket__student')

        # Phase 9: Appeals & Extension Requests
        from benefits.models import DeadlineExtension, TicketAppeal
        pending_appeals = dept_tickets.filter(status=TicketStatus.APPEALED).select_related('student', 'category')
        pending_extensions = DeadlineExtension.objects.filter(
            ticket__student__department=department,
            status='PENDING'
        ).select_related('ticket', 'ticket__student', 'requestor')

        # Recent departmental audit logs
        recent_audits = AuditLog.objects.filter(
            Q(user__department=department) | Q(reason__icontains=department.code)
        ).select_related('user').order_by('-timestamp')[:12]

        return {
            'department': department,
            'policy': policy,
            'min_pct': min_pct,
            'total_students': total_students,
            'dept_avg_pct': dept_avg_pct,
            'distribution': {
                'safe_count': len(safe_students),
                'shortage_count': len(shortage_students),
                'critical_count': len(critical_students),
                'safe_students': safe_students,
                'shortage_students': shortage_students,
                'critical_students': critical_students,
            },
            'charts': {
                'distribution': {
                    'labels': ['Safe (>=85%)', 'Shortage (75-84%)', 'Critical (<75%)'],
                    'data': [len(safe_students), len(shortage_students), len(critical_students)],
                },
                'sections': {
                    'labels': section_labels,
                    'data': section_avgs,
                },
                'subjects': {
                    'labels': subject_labels,
                    'data': subject_avgs,
                },
                'semesters': {
                    'labels': semester_labels,
                    'data': semester_avgs,
                },
                'monthly_trend': {
                    'labels': dept_trend_labels,
                    'data': dept_trend_data,
                },
                'categories': {
                    'labels': cat_labels,
                    'data': cat_data,
                },
                'ticket_status': ticket_status_map,
            },
            'approvals_hub': {
                'corrections': pending_corrections,
                'corrections_count': pending_corrections.count(),
                'medical_tickets': pending_medical_tickets,
                'medical_tickets_count': pending_medical_tickets.count(),
                'event_tickets': pending_event_tickets,
                'event_tickets_count': pending_event_tickets.count(),
                'exception_tickets': exception_tickets,
                'exception_tickets_count': exception_tickets.count(),
                'uncertified_batches': uncertified_event_batches,
                'uncertified_batches_count': uncertified_event_batches.count(),
                'anomaly_flags': anomaly_flags,
                'anomaly_flags_count': anomaly_flags.count(),
                'appeals': pending_appeals,
                'appeals_count': pending_appeals.count(),
                'extensions': pending_extensions,
                'extensions_count': pending_extensions.count(),
                'overdue_count': overdue_tickets_count,
                'total_pending': (
                    pending_corrections.count() +
                    pending_medical_tickets.count() +
                    pending_event_tickets.count() +
                    exception_tickets.count() +
                    pending_appeals.count() +
                    pending_extensions.count() +
                    uncertified_event_batches.count() +
                    anomaly_flags.count()
                ),
            },
            'recent_audits': recent_audits,
        }

    @staticmethod
    def get_admin_analytics():
        """
        System Administrator Analytics Hub:
        - System user role metrics
        - Active vs Inactive accounts
        - Cross-department attendance & student comparison
        - Security & authentication events
        - System configuration & integrity metrics
        """
        total_users = User.objects.count()
        active_users = User.objects.filter(is_active=True).count()
        inactive_users = User.objects.filter(is_active=False).count()

        role_counts = {
            'students': User.objects.filter(role=UserRole.STUDENT).count(),
            'lecturers': User.objects.filter(role=UserRole.LECTURER).count(),
            'coordinators': User.objects.filter(role=UserRole.EVENT_COORDINATOR).count(),
            'hods': User.objects.filter(role__in=[UserRole.HOD, UserRole.UG_COORDINATOR]).count(),
            'admins': User.objects.filter(role=UserRole.ADMIN).count(),
        }

        # Department comparisons
        departments = Department.objects.all().order_by('name')
        dept_labels = []
        dept_student_counts = []
        dept_attendance_avgs = []

        for dept in departments:
            dept_labels.append(dept.code)
            stus = StudentProfile.objects.filter(department=dept, is_active=True)
            dept_student_counts.append(stus.count())

            policy = AttendanceCalculatorService.get_effective_policy(dept)
            if stus.exists():
                pcts = [AttendanceCalculatorService.calculate_overall_attendance(s, policy)['effective_percentage'] for s in stus[:50]]
                dept_attendance_avgs.append(round(sum(pcts) / len(pcts), 1))
            else:
                dept_attendance_avgs.append(100.0)

        # Integrity & system throughput
        total_sessions = ClassSession.objects.count()
        total_tickets = BenefitTicket.objects.count()
        total_certs = OfficialAccreditationCertificate.objects.count()
        total_anomalies_flagged = DocumentAnomalyReport.objects.filter(
            status__in=[RiskVerificationStatus.NEEDS_REVIEW, RiskVerificationStatus.HIGH_PRIORITY_REVIEW]
        ).count()

        recent_audits = AuditLog.objects.select_related('user').order_by('-timestamp')[:15]
        security_events = AuditLog.objects.filter(
            Q(action__icontains='LOGIN') | Q(action__icontains='AUTH') | Q(action__icontains='PASSWORD') | Q(action__icontains='SECURITY')
        ).select_related('user').order_by('-timestamp')[:10]

        return {
            'total_users': total_users,
            'active_users': active_users,
            'inactive_users': inactive_users,
            'role_counts': role_counts,
            'departments_count': departments.count(),
            'department_comparison': {
                'labels': dept_labels,
                'students': dept_student_counts,
                'attendance_avgs': dept_attendance_avgs,
            },
            'system_metrics': {
                'total_sessions': total_sessions,
                'total_tickets': total_tickets,
                'total_certificates': total_certs,
                'anomalies_flagged': total_anomalies_flagged,
            },
            'recent_audits': recent_audits,
            'security_events': security_events,
        }

    @staticmethod
    def get_coordinator_analytics(user):
        """
        Event Coordinator Analytics:
        - Events summary (total, active, completed, draft)
        - Participant import batches (total rows, matched, unmatched, duplicates)
        - Batches pending certification
        - Event benefit tickets linked to coordinator's events
        """
        events = Event.objects.all().order_by('-start_date')
        total_events = events.count()
        active_events = events.filter(event_status='ACTIVE').count()
        completed_events = events.filter(event_status='COMPLETED').count()

        batches = EventImportBatch.objects.select_related('event', 'uploaded_by').order_by('-created_at')
        total_batches = batches.count()
        uncertified_batches = batches.filter(is_certified=False)
        uncertified_count = uncertified_batches.count()

        total_rows_imported = sum(b.total_rows for b in batches)
        total_matched = sum(b.matched_count for b in batches)
        total_unmatched = sum((b.not_found_count or 0) + (b.invalid_count or 0) for b in batches)
        total_duplicates = sum(b.duplicate_count or 0 for b in batches)

        event_tickets = BenefitTicket.objects.filter(linked_event__isnull=False).select_related('student', 'linked_event', 'category').order_by('-created_at')[:10]

        return {
            'events': events[:8],
            'total_events': total_events,
            'active_events': active_events,
            'completed_events': completed_events,
            'batches': batches[:8],
            'total_batches': total_batches,
            'uncertified_batches': uncertified_batches,
            'uncertified_count': uncertified_count,
            'metrics': {
                'total_rows': total_rows_imported,
                'matched': total_matched,
                'unmatched': total_unmatched,
                'duplicates': total_duplicates,
            },
            'recent_tickets': event_tickets,
        }
