import csv
import io
import json
import openpyxl
from datetime import timedelta
from decimal import Decimal
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from academic.models import ClassSection, LecturerProfile, StudentProfile, Subject, SubjectAssignment
from accounts.models import UserRole
from accounts.permissions import HOD_EQUIVALENT_ROLES, admin_required, hod_required, is_hod_equivalent, lecturer_required, role_required, student_required
from core.models import Department
from core.services import log_audit
from .forms import (
    AttendanceCorrectionRequestForm, AttendancePolicyForm,
    ClassSessionCreateForm, HODCorrectionReviewForm
)
from .models import (
    AdjustmentStatus, AttendanceCorrectionRequest, AttendanceEditLog,
    AttendancePolicy, AttendanceRecord, CalculationRule, ClassSession,
    CorrectionStatus, PhysicalAttendance, SessionStatus
)
from .services.calculator import AttendanceCalculatorService


# ==========================================
# 1. STUDENT ATTENDANCE DASHBOARD
# ==========================================

@student_required
def student_attendance_dashboard(request):
    """
    Comprehensive, database-backed student attendance portal.
    Features physical vs adjusted percentages, 85% compliance badges,
    classes-needed math, what-if simulator, and Chart.js analytics.
    """
    student = StudentProfile.objects.select_related('department', 'class_section').filter(
        user=request.user
    ).first()
    if not student:
        messages.warning(request, "Your student profile is currently being configured by the academic office.")
        return redirect('academic:my_profile')

    policy = AttendanceCalculatorService.get_effective_policy(student.department)
    overall_data = AttendanceCalculatorService.calculate_overall_attendance(student, policy)

    # What-if calculation simulation (if submitted via GET)
    what_if_attended = int(request.GET.get('sim_attended', 0))
    what_if_missed = int(request.GET.get('sim_missed', 0))
    what_if_result = None
    if what_if_attended > 0 or what_if_missed > 0:
        what_if_result = AttendanceCalculatorService.simulate_what_if(
            student, what_if_attended, what_if_missed
        )

    # Recent conducted session records for the student
    recent_records = AttendanceRecord.objects.filter(
        student=student,
        session__status=SessionStatus.CONDUCTED
    ).select_related('session', 'session__subject', 'session__lecturer').order_by('-session__date', '-session__period_number')[:10]

    # Chart.js data preparation
    subject_labels = [s['subject_code'] for s in overall_data['subject_details']]
    physical_data = [s['physical_percentage'] for s in overall_data['subject_details']]
    adjusted_data = [s['adjusted_percentage'] for s in overall_data['subject_details']]

    context = {
        'student': student,
        'overall': overall_data,
        'policy': policy,
        'recent_records': recent_records,
        'what_if_result': what_if_result,
        'what_if_attended': what_if_attended,
        'what_if_missed': what_if_missed,
        'chart_labels': json.dumps(subject_labels),
        'chart_physical': json.dumps(physical_data),
        'chart_adjusted': json.dumps(adjusted_data),
        'min_attendance_threshold': float(policy.min_attendance_pct),
    }
    return render(request, 'attendance/student_dashboard.html', context)


# ==========================================
# 2. LECTURER ATTENDANCE DASHBOARD & WORKFLOW
# ==========================================

@lecturer_required
def lecturer_attendance_dashboard(request):
    """
    Lecturer Attendance Workspace:
    Assigned subjects & sections, today's schedule, session history,
    and correction request tracker.
    """
    lecturer = LecturerProfile.objects.select_related('department').filter(user=request.user).first()
    if not lecturer:
        messages.warning(request, "Your faculty profile is currently being configured by the academic office.")
        return redirect('academic:my_assignments')

    assignments = SubjectAssignment.objects.filter(
        lecturer=lecturer,
        is_active=True
    ).select_related('subject', 'class_section', 'class_section__department')

    today = timezone.now().date()
    today_sessions = ClassSession.objects.filter(
        lecturer=lecturer,
        date=today
    ).select_related('subject', 'class_section').order_by('period_number')

    recent_sessions = ClassSession.objects.filter(
        lecturer=lecturer
    ).select_related('subject', 'class_section').annotate(
        present_count=Count('records', filter=Q(records__physical_status=PhysicalAttendance.PRESENT)),
        total_students=Count('records')
    ).order_by('-date', '-period_number')[:15]

    my_corrections = AttendanceCorrectionRequest.objects.filter(
        requested_by=request.user
    ).select_related('student', 'session__subject').order_by('-created_at')[:8]

    return render(request, 'attendance/lecturer_dashboard.html', {
        'lecturer': lecturer,
        'assignments': assignments,
        'today': today,
        'today_sessions': today_sessions,
        'recent_sessions': recent_sessions,
        'my_corrections': my_corrections,
    })


@lecturer_required
def session_create_view(request):
    """
    Step 1: Lecturer schedules a class session for an authorized subject & cohort.
    """
    lecturer = get_object_or_404(LecturerProfile, user=request.user)

    if request.method == 'POST':
        form = ClassSessionCreateForm(request.POST, lecturer=lecturer)
        if form.is_valid():
            session = form.save(commit=False)
            session.lecturer = lecturer
            session.created_by = request.user
            session.status = SessionStatus.DRAFT
            session.save()

            log_audit(
                action='SESSION_CREATED',
                request=request,
                target_model='ClassSession',
                target_record_id=str(session.id),
                reason=f"Initiated session for {session.subject.code} on {session.date}",
                metadata={'subject': session.subject.code, 'date': str(session.date)}
            )
            return redirect('attendance:mark_attendance', session_id=session.id)
    else:
        form = ClassSessionCreateForm(lecturer=lecturer)

    return render(request, 'attendance/session_create.html', {
        'form': form,
        'lecturer': lecturer,
    })


@lecturer_required
def attendance_marking_view(request, session_id):
    """
    Step 2: Interactive attendance marking table.
    Loads student roster for the session's section with quick batch toggles
    (Mark All Present, Mark All Absent), draft save, and final submission.
    """
    lecturer = get_object_or_404(LecturerProfile, user=request.user)
    session = get_object_or_404(
        ClassSession.objects.select_related('subject', 'class_section', 'department'),
        pk=session_id
    )

    # Permission verify: only the assigned lecturer or admin can mark
    if session.lecturer != lecturer and not request.user.is_administrator:
        raise PermissionDenied("You are not authorized to mark attendance for this session.")

    # Retrieve all active students enrolled in this class section
    students = StudentProfile.objects.filter(
        class_section=session.class_section,
        is_active=True
    ).order_by('usn')

    # Load existing attendance records if previously saved as draft
    existing_records = {
        r.student_id: r for r in AttendanceRecord.objects.filter(session=session)
    }

    if request.method == 'POST':
        action = request.POST.get('action', 'submit')

        with transaction.atomic():
            for student in students:
                field_name = f"status_{student.id}"
                chosen_status = request.POST.get(field_name, PhysicalAttendance.PRESENT)

                record, created = AttendanceRecord.objects.get_or_create(
                    session=session,
                    student=student,
                    defaults={'physical_status': chosen_status}
                )
                if not created and record.physical_status != chosen_status:
                    record.physical_status = chosen_status
                    record.save(update_fields=['physical_status', 'updated_at'])

            if action == 'submit':
                session.status = SessionStatus.CONDUCTED
                session.save(update_fields=['status', 'updated_at'])

                log_audit(
                    action='ATTENDANCE_SUBMITTED',
                    request=request,
                    target_model='ClassSession',
                    target_record_id=str(session.id),
                    reason=f"Submitted attendance for {session.subject.code} on {session.date}",
                    metadata={'subject': session.subject.code, 'student_count': students.count()}
                )
                messages.success(request, f"Attendance for {session.subject.code} ({session.date}) submitted successfully.")
                return redirect('attendance:session_detail', session_id=session.id)
            else:
                session.status = SessionStatus.DRAFT
                session.save(update_fields=['status', 'updated_at'])
                messages.info(request, "Draft attendance saved successfully. Remember to submit before class end.")
                return redirect('attendance:lecturer_dashboard')

    return render(request, 'attendance/mark_attendance.html', {
        'session': session,
        'students': students,
        'existing_records': existing_records,
        'total_count': students.count(),
    })


def session_detail_view(request, session_id):
    """
    Detailed session view displaying captured attendance records,
    present vs absent counts, OD benefit tags, and correction links.
    """
    session = get_object_or_404(
        ClassSession.objects.select_related('subject', 'class_section', 'lecturer', 'department'),
        pk=session_id
    )

    records = session.records.select_related('student', 'adjustment_by').order_by('student__usn')
    present_count = records.filter(physical_status=PhysicalAttendance.PRESENT).count()
    absent_count = records.filter(physical_status=PhysicalAttendance.ABSENT).count()
    od_count = records.filter(adjustment_status=AdjustmentStatus.APPROVED_OD).count()
    medical_count = records.filter(adjustment_status=AdjustmentStatus.EXCUSED_MEDICAL).count()

    return render(request, 'attendance/session_detail.html', {
        'session': session,
        'records': records,
        'present_count': present_count,
        'absent_count': absent_count,
        'od_count': od_count,
        'medical_count': medical_count,
        'total_count': records.count(),
    })


@lecturer_required
def request_correction_view(request, record_id):
    """
    Lecturer submits a formal attendance correction request for a student
    requiring HOD authorization.
    """
    record = get_object_or_404(
        AttendanceRecord.objects.select_related('session', 'student', 'session__subject', 'session__lecturer'),
        pk=record_id
    )

    # Permission check: Only conducting lecturer can request correction
    if record.session.lecturer.user != request.user and not request.user.is_administrator:
        raise PermissionDenied("You can only request corrections for sessions you conducted.")

    if request.method == 'POST':
        form = AttendanceCorrectionRequestForm(request.POST)
        if form.is_valid():
            req = form.save(commit=False)
            req.session = record.session
            req.student = record.student
            req.record = record
            req.requested_by = request.user
            req.previous_status = record.physical_status
            req.status = CorrectionStatus.PENDING
            req.save()

            log_audit(
                action='CORRECTION_REQUESTED',
                request=request,
                target_model='AttendanceCorrectionRequest',
                target_record_id=str(req.id),
                reason=f"Correction requested for {record.student.usn} ({req.previous_status} -> {req.requested_status})",
                metadata={'student': record.student.usn, 'reason': req.reason}
            )
            messages.success(request, f"Correction request for {record.student.usn} submitted for HOD review.")
            return redirect('attendance:session_detail', session_id=record.session.id)
    else:
        initial = {
            'requested_status': PhysicalAttendance.PRESENT if record.physical_status == PhysicalAttendance.ABSENT else PhysicalAttendance.ABSENT
        }
        form = AttendanceCorrectionRequestForm(initial=initial)

    return render(request, 'attendance/request_correction.html', {
        'form': form,
        'record': record,
    })


# ==========================================
# 3. HOD ATTENDANCE DASHBOARD & WORKFLOW
# ==========================================

@role_required(*HOD_EQUIVALENT_ROLES, UserRole.ADMIN)
def hod_attendance_dashboard(request):
    """
    Head of Department & Admin Attendance Shortage & Audit Desk:
    Department-wide attendance statistics, low-attendance alert roster (< 85%),
    subject overview, and correction approval queue.
    """
    user = request.user
    dept_filter = request.GET.get('department', '').strip()
    all_departments = Department.objects.filter(is_active=True).order_by('code')

    if user.is_administrator:
        department = Department.objects.filter(id=dept_filter).first() if dept_filter else user.department
    else:
        department = user.department
        if not department:
            messages.error(request, "No department associated with your HOD profile.")
            return redirect('core:hod_dashboard')

    policy = AttendanceCalculatorService.get_effective_policy(department)
    min_pct = float(policy.min_attendance_pct)

    # Filters
    sem_filter = request.GET.get('semester', '').strip()
    section_filter = request.GET.get('section', '').strip()
    subject_filter = request.GET.get('subject', '').strip()
    search_query = request.GET.get('q', '').strip()

    students_query = StudentProfile.objects.filter(is_active=True).select_related(
        'department', 'class_section', 'user'
    ).order_by('usn')

    if department:
        students_query = students_query.filter(department=department)

    if sem_filter:
        try:
            sem_val = int(sem_filter)
            students_query = students_query.filter(
                Q(class_section__semester=sem_val) | Q(class_section__isnull=True, semester=sem_val)
            )
        except ValueError:
            pass

    if section_filter:
        students_query = students_query.filter(class_section_id=section_filter)

    selected_subject = None
    if subject_filter:
        selected_subject = Subject.objects.filter(id=subject_filter).select_related('department').first()
        if selected_subject:
            students_query = students_query.filter(
                department=selected_subject.department
            ).filter(
                Q(class_section__semester=selected_subject.semester) |
                Q(class_section__isnull=True, semester=selected_subject.semester)
            )

    if search_query:
        students_query = students_query.filter(
            Q(usn__icontains=search_query) |
            Q(full_name__icontains=search_query) |
            Q(email__icontains=search_query)
        )

    students_query = students_query.distinct()

    # Calculate attendance using centralized AttendanceCalculatorService
    student_summaries = []
    shortage_students = []

    for stu in students_query[:100]:  # Limit for responsive dashboard display
        stu_policy = policy if department else AttendanceCalculatorService.get_effective_policy(stu.department)
        if selected_subject:
            calc = AttendanceCalculatorService.calculate_subject_attendance(stu, selected_subject, stu_policy)
            calc['classes_needed_text'] = calc.get('projection_notes', '')
        else:
            calc = AttendanceCalculatorService.calculate_overall_attendance(stu, stu_policy)
        calc['student'] = stu
        student_summaries.append(calc)
        if calc['is_shortage']:
            shortage_students.append(calc)

    # Filter dropdown options
    sections_qs = ClassSection.objects.filter(is_active=True).select_related('department').order_by('department__code', 'semester', 'section')
    subjects_qs = Subject.objects.filter(is_active=True).annotate(
        sessions_count=Count('sessions', filter=Q(sessions__status=SessionStatus.CONDUCTED))
    ).order_by('code')
    corrections_qs = AttendanceCorrectionRequest.objects.filter(
        status=CorrectionStatus.PENDING
    ).select_related('student', 'session__subject', 'requested_by', 'record').order_by('-created_at')

    if department:
        sections_qs = sections_qs.filter(department=department)
        subjects_qs = subjects_qs.filter(department=department)
        corrections_qs = corrections_qs.filter(session__department=department)

    # Department overall average attendance
    if student_summaries:
        total_p = sum(s['effective_percentage'] for s in student_summaries)
        dept_avg_pct = round(total_p / len(student_summaries), 2)
    else:
        dept_avg_pct = 100.0

    return render(request, 'attendance/hod_dashboard.html', {
        'department': department,
        'all_departments': all_departments,
        'policy': policy,
        'min_pct': min_pct,
        'dept_avg_pct': dept_avg_pct,
        'total_students_monitored': len(student_summaries),
        'shortage_count': len(shortage_students),
        'shortage_students': shortage_students,
        'subjects': subjects_qs,
        'sections': sections_qs,
        'pending_corrections': corrections_qs,
        'selected_dept': dept_filter,
        'selected_sem': sem_filter,
        'selected_section': section_filter,
        'selected_subject': subject_filter,
        'search_query': search_query,
    })


@hod_required
def hod_review_correction_view(request, request_id):
    """
    HOD final review: Approve or reject attendance correction.
    Upon approval, updates attendance record, logs edit history, and preserves audit trail.
    """
    corr_req = get_object_or_404(
        AttendanceCorrectionRequest.objects.select_related('session', 'student', 'record', 'session__department'),
        pk=request_id
    )

    # Scoping check: HOD / UG Coordinator must match department
    if is_hod_equivalent(request.user) and request.user.department_id != corr_req.session.department_id:
        raise PermissionDenied("Unauthorized: This correction request belongs to another department.")

    if request.method == 'POST':
        form = HODCorrectionReviewForm(request.POST)
        if form.is_valid():
            decision = form.cleaned_data['decision']
            comments = form.cleaned_data['comments']

            with transaction.atomic():
                if decision == 'APPROVE':
                    # Log edit history
                    AttendanceEditLog.objects.create(
                        record=corr_req.record,
                        edited_by=request.user,
                        previous_physical_status=corr_req.record.physical_status,
                        new_physical_status=corr_req.requested_status,
                        previous_adjustment_status=corr_req.record.adjustment_status,
                        new_adjustment_status=corr_req.record.adjustment_status,
                        reason=f"HOD Approved: {corr_req.reason} | Notes: {comments}"
                    )

                    # Update record
                    corr_req.record.physical_status = corr_req.requested_status
                    corr_req.record.save(update_fields=['physical_status', 'updated_at'])

                    corr_req.status = CorrectionStatus.APPROVED
                    action_tag = 'CORRECTION_APPROVED'
                    msg = f"Correction for {corr_req.student.usn} approved and attendance record updated."
                else:
                    corr_req.status = CorrectionStatus.REJECTED
                    action_tag = 'CORRECTION_REJECTED'
                    msg = f"Correction for {corr_req.student.usn} was rejected."

                corr_req.reviewed_by = request.user
                corr_req.reviewed_at = timezone.now()
                corr_req.review_comments = comments
                corr_req.save()

                log_audit(
                    action=action_tag,
                    request=request,
                    target_model='AttendanceCorrectionRequest',
                    target_record_id=str(corr_req.id),
                    reason=f"HOD {decision} correction for {corr_req.student.usn}",
                    metadata={'status': corr_req.status, 'comments': comments}
                )

            messages.success(request, msg)
            return redirect('attendance:hod_dashboard')

    return redirect('attendance:hod_dashboard')


@hod_required
def attendance_policy_view(request):
    """
    Configure department-specific attendance rules and thresholds.
    """
    dept = request.user.department
    if not dept and not request.user.is_administrator:
        raise PermissionDenied("Department association required.")

    policy, _ = AttendancePolicy.objects.get_or_create(department=dept)

    if request.method == 'POST':
        form = AttendancePolicyForm(request.POST, instance=policy)
        if form.is_valid():
            form.save()
            log_audit(
                action='ATTENDANCE_POLICY_UPDATED',
                request=request,
                target_model='AttendancePolicy',
                target_record_id=str(policy.id),
                reason=f"Updated attendance policy for {dept.code if dept else 'College'}",
                metadata={'min_pct': str(policy.min_attendance_pct), 'od_rule': policy.od_calculation_rule}
            )
            messages.success(request, "Department attendance policy configuration saved.")
            return redirect('attendance:hod_dashboard')
    else:
        form = AttendancePolicyForm(instance=policy)

    return render(request, 'attendance/policy_config.html', {
        'form': form,
        'department': dept,
    })


# ==========================================
# 4. DOWNLOADABLE ATTENDANCE REPORTS
# ==========================================

def export_attendance_report(request):
    """
    Generates downloadable CSV or Excel reports for authorized faculty, HOD, and Admin.
    Report types:
    - 'SHORTAGE': Low attendance critical list (< 85%)
    - 'STUDENT_LOG': Full session-by-session log for a student
    - 'SECTION_SUMMARY': Matrix of all students in a section with overall percentages
    """
    report_type = request.GET.get('type', 'SHORTAGE')
    export_format = request.GET.get('format', 'CSV').upper()
    dept_id = request.GET.get('department')
    sec_id = request.GET.get('section')

    # Security check: HOD / UG Coordinator restricted to own department
    if is_hod_equivalent(request.user):
        dept = request.user.department
    elif request.user.is_administrator:
        dept = Department.objects.filter(id=dept_id).first() if dept_id else Department.objects.first()
    else:
        raise PermissionDenied("Only HOD and Administrators can export attendance reports.")

    policy = AttendanceCalculatorService.get_effective_policy(dept)
    students = StudentProfile.objects.filter(department=dept, is_active=True).order_by('usn')
    if sec_id:
        students = students.filter(class_section_id=sec_id)

    if report_type == 'SHORTAGE':
        filename = f"AttendSync_Shortage_Report_{dept.code}_{timezone.now():%Y%m%d}"
        headers = ["USN", "Student Name", "Semester", "Section", "Total Conducted", "Attended", "Attendance %", "Deficit to 85%", "Classes Needed to Reach 85%"]
        data_rows = []

        for stu in students:
            calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)
            if calc['is_shortage']:
                data_rows.append([
                    stu.usn,
                    stu.full_name,
                    stu.semester,
                    stu.section,
                    calc['total_conducted'],
                    calc['physical_present'],
                    f"{calc['effective_percentage']}%",
                    f"-{calc['shortage_deficit']}%",
                    f"{calc['classes_needed']} classes",
                ])

    else:  # SECTION_SUMMARY
        filename = f"AttendSync_Attendance_Summary_{dept.code}_{timezone.now():%Y%m%d}"
        headers = ["USN", "Student Name", "Semester", "Section", "Conducted", "Attended", "Absent", "Approved OD", "Physical %", "Adjusted %", "Status"]
        data_rows = []

        for stu in students:
            calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)
            data_rows.append([
                stu.usn,
                stu.full_name,
                stu.semester,
                stu.section,
                calc['total_conducted'],
                calc['physical_present'],
                calc['physical_absent'],
                calc['approved_od'],
                f"{calc['physical_percentage']}%",
                f"{calc['adjusted_percentage']}%",
                calc['status_band'],
            ])

    if export_format == 'EXCEL':
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Attendance_Report"
        ws.append(headers)
        for r in data_rows:
            ws.append(r)

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        response = HttpResponse(output.getvalue(), content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        response['Content-Disposition'] = f'attachment; filename="{filename}.xlsx"'
        return response

    else:  # CSV default
        response = HttpResponse(content_type='text/csv')
        response['Content-Disposition'] = f'attachment; filename="{filename}.csv"'
        writer = csv.writer(response)
        writer.writerow(headers)
        writer.writerows(data_rows)
        return response
