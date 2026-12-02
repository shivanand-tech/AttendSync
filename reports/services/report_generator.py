"""
AttendSync Comprehensive Report Generator
Generates institutional reports in PDF (PyMuPDF), Excel (OpenPyXL), and CSV formats.
Enforces strict security, formula injection defense, and medical privacy.
"""

import csv
import io
from datetime import date, datetime
from django.utils import timezone
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
import pymupdf

from accounts.models import User, UserRole
from accounts.permissions import is_hod_equivalent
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
    AttendancePolicy,
    AttendanceRecord,
    ClassSession,
    PhysicalAttendance,
)
from attendance.services.calculator import AttendanceCalculatorService
from benefits.models import BenefitCategory, BenefitTicket, TicketStatus, TicketTimeline
from events.models import Event, EventImportBatch, EventParticipant
from medical.models import HumanVerificationStatus, MedicalDocument
from integrity.models import (
    DocumentAnomalyReport,
    OfficialAccreditationCertificate,
)


def sanitize_cell(value):
    """
    Prevents CSV / Excel formula injection attacks by prepending a single quote
    if the string begins with =, +, -, @, tab, or carriage return.
    """
    if value is None:
        return ""
    val_str = str(value)
    if val_str and val_str[0] in ('=', '+', '-', '@', '\t', '\r'):
        return "'" + val_str
    return val_str


class ReportGenerator:

    @staticmethod
    def get_report_data(report_type, user, filters=None):
        """
        Builds title, metadata dict, headers list, and rows list for the requested report type.
        """
        filters = filters or {}
        now_str = timezone.now().strftime('%Y-%m-%d %H:%M')

        if report_type == 'STUDENT_ATTENDANCE':
            return ReportGenerator._build_student_attendance(user, filters, now_str)
        elif report_type == 'SUBJECT_ATTENDANCE':
            return ReportGenerator._build_subject_attendance(user, filters, now_str)
        elif report_type == 'SEMESTER_ATTENDANCE':
            return ReportGenerator._build_semester_attendance(user, filters, now_str)
        elif report_type == 'SECTION_ATTENDANCE':
            return ReportGenerator._build_section_attendance(user, filters, now_str)
        elif report_type == 'DEPARTMENT_ATTENDANCE':
            return ReportGenerator._build_department_attendance(user, filters, now_str)
        elif report_type == 'LOW_ATTENDANCE':
            return ReportGenerator._build_low_attendance(user, filters, now_str)
        elif report_type == 'BENEFIT_APPLICATIONS':
            return ReportGenerator._build_benefit_applications(user, filters, now_str)
        elif report_type == 'EVENT_PARTICIPATION':
            return ReportGenerator._build_event_participation(user, filters, now_str)
        elif report_type == 'MEDICAL_APPLICATION_STATUS':
            return ReportGenerator._build_medical_application_status(user, filters, now_str)
        elif report_type == 'APPROVAL_HISTORY':
            return ReportGenerator._build_approval_history(user, filters, now_str)
        elif report_type == 'TICKET_DEADLINE':
            return ReportGenerator._build_ticket_deadline(user, filters, now_str)
        elif report_type == 'AUDIT_REPORT':
            return ReportGenerator._build_audit_report(user, filters, now_str)
        else:
            raise ValueError(f"Unsupported report type: {report_type}")

    # -------------------------------------------------------------
    # Builders for each report type
    # -------------------------------------------------------------

    @staticmethod
    def _build_student_attendance(user, filters, now_str):
        student_id = filters.get('student_id')
        if user.role == UserRole.STUDENT:
            student_profile = StudentProfile.objects.filter(user=user).first()
        elif student_id:
            student_profile = StudentProfile.objects.filter(id=student_id).first()
        else:
            student_profile = StudentProfile.objects.filter(department=user.department).first()

        if not student_profile:
            return "Student Attendance Report", {"Generated": now_str}, ["Subject Code", "Subject Name", "Conducted", "Attended", "Absent", "OD", "Medical", "Effective %", "Status"], []

        policy = AttendanceCalculatorService.get_effective_policy(student_profile.department)
        overall = AttendanceCalculatorService.calculate_overall_attendance(student_profile, policy)

        title = f"Student Attendance Report — {student_profile.usn}"
        sem_sec = (
            f"Sem {student_profile.class_section.semester} - {student_profile.class_section.section}"
            if student_profile.class_section
            else (f"Sem {student_profile.semester} - {student_profile.section}" if student_profile.semester else "N/A")
        )
        metadata = {
            "Student Name": student_profile.full_name,
            "USN": student_profile.usn,
            "Department": student_profile.department.name if student_profile.department else "General",
            "Semester / Section": sem_sec,
            "Overall Attendance": f"{overall['effective_percentage']}%",
            "Shortage Status": f"{overall['status_band']} ({'Shortage < ' + str(overall['min_attendance_requirement']) + '%' if overall['is_shortage'] else 'Compliant'})",
            "Generated At": now_str,
        }
        headers = ["Subject Code", "Subject Name", "Conducted", "Attended", "Absent", "OD Benefit", "Medical Benefit", "Effective %", "85% Status"]
        rows = []
        for s in overall.get('subject_details', []):
            pct = s.get('effective_percentage', 0.0)
            status_text = "COMPLIANT" if pct >= overall['min_attendance_requirement'] else "SHORTAGE"
            rows.append([
                s.get('code', s.get('subject_code', '')),
                s.get('name', s.get('subject_name', '')),
                s.get('total_conducted', s.get('conducted', 0)),
                s.get('physical_present', s.get('present', 0)),
                s.get('physical_absent', s.get('absent', 0)),
                s.get('approved_od', s.get('od', 0)),
                s.get('excused_medical', s.get('medical', 0)),
                f"{pct}%",
                status_text,
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_subject_attendance(user, filters, now_str):
        subject_id = filters.get('subject_id')
        if subject_id:
            subject = Subject.objects.filter(id=subject_id).first()
        elif user.role == UserRole.LECTURER:
            assign = SubjectAssignment.objects.filter(lecturer__user=user, is_active=True).first()
            subject = assign.subject if assign else None
        else:
            subject = Subject.objects.filter(department=user.department).first()

        if not subject:
            return "Subject Attendance Report", {"Generated": now_str}, ["USN", "Student Name", "Conducted", "Attended", "Effective %", "Status"], []

        department = subject.department
        policy = AttendanceCalculatorService.get_effective_policy(department)
        students = StudentProfile.objects.filter(
            department=department,
            class_section__semester=subject.semester,
            is_active=True,
        ).order_by('usn')

        title = f"Subject Attendance Report — {subject.code}: {subject.name}"
        metadata = {
            "Subject Code": subject.code,
            "Subject Name": subject.name,
            "Semester": f"Sem {subject.semester}",
            "Department": department.name,
            "Total Monitored Students": students.count(),
            "Generated At": now_str,
        }
        headers = ["USN", "Student Name", "Cohort", "Conducted", "Attended", "OD Credit", "Medical Credit", "Effective %", "Compliance"]
        rows = []
        for stu in students:
            calc = AttendanceCalculatorService.calculate_subject_attendance(stu, subject, policy)
            pct = calc['effective_percentage']
            status_text = "COMPLIANT" if pct >= float(policy.min_attendance_pct) else "SHORTAGE"
            sec_str = f"Sem {stu.class_section.semester}-{stu.class_section.section}" if stu.class_section else "N/A"
            rows.append([
                stu.usn,
                stu.full_name,
                sec_str,
                calc['total_conducted'],
                calc['physical_present'],
                calc['approved_od'],
                calc['excused_medical'],
                f"{pct}%",
                status_text,
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_semester_attendance(user, filters, now_str):
        sem_num = int(filters.get('semester', 5))
        dept = user.department if user.department else Department.objects.first()
        policy = AttendanceCalculatorService.get_effective_policy(dept)

        students = StudentProfile.objects.filter(
            department=dept,
            class_section__semester=sem_num,
            is_active=True,
        ).order_by('class_section__section', 'usn')

        title = f"Semester {sem_num} Attendance Master Report"
        metadata = {
            "Department": dept.name,
            "Semester": f"Semester {sem_num}",
            "Total Students": students.count(),
            "Generated At": now_str,
        }
        headers = ["USN", "Student Name", "Section", "Total Conducted", "Attended", "OD / Med", "Effective %", "Status Band"]
        rows = []
        for stu in students:
            calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)
            sec_name = stu.class_section.section if stu.class_section else "N/A"
            rows.append([
                stu.usn,
                stu.full_name,
                sec_name,
                calc['total_conducted'],
                calc['physical_present'],
                calc['approved_od'] + calc['excused_medical'],
                f"{calc['effective_percentage']}%",
                calc['status_band'],
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_section_attendance(user, filters, now_str):
        sec_id = filters.get('section_id')
        if sec_id:
            section = ClassSection.objects.filter(id=sec_id).first()
        else:
            section = ClassSection.objects.filter(department=user.department).first()

        if not section:
            return "Section Attendance Report", {"Generated": now_str}, ["USN", "Student Name", "Effective %"], []

        dept = section.department
        policy = AttendanceCalculatorService.get_effective_policy(dept)
        students = StudentProfile.objects.filter(class_section=section, is_active=True).order_by('usn')

        title = f"Section Attendance Report — Sem {section.semester} ({section.section})"
        metadata = {
            "Department": dept.name,
            "Cohort": f"Sem {section.semester} - Section {section.section}",
            "Academic Year": section.academic_year,
            "Total Students": students.count(),
            "Generated At": now_str,
        }
        headers = ["USN", "Student Name", "Conducted", "Attended", "Absent", "OD / Med", "Effective %", "Safe Margin", "Classes Needed"]
        rows = []
        for stu in students:
            calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)
            rows.append([
                stu.usn,
                stu.full_name,
                calc['total_conducted'],
                calc['physical_present'],
                calc['physical_absent'],
                calc['approved_od'] + calc['excused_medical'],
                f"{calc['effective_percentage']}%",
                f"{calc['safe_bunk_margin']} safe" if calc['safe_bunk_margin'] > 0 else "0",
                calc['classes_needed'],
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_department_attendance(user, filters, now_str):
        dept = user.department if user.department else Department.objects.first()
        policy = AttendanceCalculatorService.get_effective_policy(dept)
        students = StudentProfile.objects.filter(department=dept, is_active=True).order_by('class_section__semester', 'usn')

        title = f"Department Master Attendance Summary — {dept.code}"
        metadata = {
            "Department Name": dept.name,
            "Department Code": dept.code,
            "Total Monitored Students": students.count(),
            "Minimum Requirement": f"{policy.min_attendance_pct}%",
            "Generated At": now_str,
        }
        headers = ["USN", "Student Name", "Cohort", "Conducted", "Attended", "OD / Med", "Effective %", "Status Band"]
        rows = []
        for stu in students:
            calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)
            sec_str = f"Sem {stu.class_section.semester}-{stu.class_section.section}" if stu.class_section else "N/A"
            rows.append([
                stu.usn,
                stu.full_name,
                sec_str,
                calc['total_conducted'],
                calc['physical_present'],
                calc['approved_od'] + calc['excused_medical'],
                f"{calc['effective_percentage']}%",
                calc['status_band'],
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_low_attendance(user, filters, now_str):
        dept = user.department if user.department else Department.objects.first()
        threshold = float(filters.get('threshold', 85.0))
        policy = AttendanceCalculatorService.get_effective_policy(dept)
        students = StudentProfile.objects.filter(department=dept, is_active=True).order_by('usn')

        title = f"Low Attendance Critical Shortage Report (< {threshold}%)"
        metadata = {
            "Department": dept.name,
            "Threshold Cutoff": f"{threshold}%",
            "Generated At": now_str,
        }
        headers = ["USN", "Student Name", "Cohort", "Conducted", "Attended", "Current %", "Classes Needed for 85%", "Risk Level"]
        rows = []
        shortage_count = 0
        for stu in students:
            calc = AttendanceCalculatorService.calculate_overall_attendance(stu, policy)
            pct = calc['effective_percentage']
            if pct < threshold:
                shortage_count += 1
                risk = "CRITICAL (<75%)" if pct < 75.0 else "SHORTAGE (<85%)"
                sec_str = f"Sem {stu.class_section.semester}-{stu.class_section.section}" if stu.class_section else "N/A"
                rows.append([
                    stu.usn,
                    stu.full_name,
                    sec_str,
                    calc['total_conducted'],
                    calc['physical_present'],
                    f"{pct}%",
                    calc['classes_needed'],
                    risk,
                ])
        metadata["Total Students Flagged"] = shortage_count
        return title, metadata, headers, rows

    @staticmethod
    def _build_benefit_applications(user, filters, now_str):
        dept = user.department if user.department else Department.objects.first()
        tickets = BenefitTicket.objects.filter(student__department=dept).select_related('student', 'category', 'assigned_lecturer').order_by('-created_at')

        cat_id = filters.get('category_id')
        if cat_id:
            tickets = tickets.filter(category_id=cat_id)

        title = f"Benefit Applications & Leave Dossier — {dept.code}"
        metadata = {
            "Department": dept.name,
            "Total Applications": tickets.count(),
            "Generated At": now_str,
        }
        headers = ["Ticket ID", "USN", "Student Name", "Category", "Start Date", "End Date", "Status", "Reviewer", "Submitted At"]
        rows = []
        for t in tickets:
            rev_name = t.assigned_lecturer.get_full_name() if t.assigned_lecturer else "Unassigned"
            rows.append([
                t.ticket_number,
                t.student.usn,
                t.student.full_name,
                t.category.name if t.category else "Other",
                t.start_date.strftime('%Y-%m-%d'),
                t.end_date.strftime('%Y-%m-%d'),
                t.status,
                rev_name,
                t.created_at.strftime('%Y-%m-%d'),
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_event_participation(user, filters, now_str):
        event_id = filters.get('event_id')
        event = None
        if event_id:
            try:
                event = Event.objects.filter(id=event_id).first()
            except (ValueError, TypeError, Exception):
                event = None

        if event:
            participants = EventParticipant.objects.filter(event=event)
            title = f"Event Participation Roster — {event.name} ({event.code})"
            event_name = f"{event.name} ({event.code})"
        elif event_id:
            participants = EventParticipant.objects.none()
            title = "Event Participation Roster"
            event_name = "Specified Event Not Found"
        else:
            participants = EventParticipant.objects.all()
            title = "Institutional Event Participation Master Roster"
            event_name = "All Registered College Events"

        # Apply semester filter if provided
        if filters.get('semester'):
            try:
                sem_val = int(filters['semester'])
                participants = participants.filter(student__class_section__semester=sem_val)
            except (ValueError, TypeError):
                pass

        # Apply section filter if provided
        if filters.get('section_id'):
            participants = participants.filter(student__class_section_id=filters['section_id'])

        # Apply department filter if provided (or if HOD restricted to dept)
        dept_id = filters.get('department_id')
        if not dept_id and is_hod_equivalent(user) and user.department:
            dept_id = user.department.id

        if dept_id:
            participants = participants.filter(student__department_id=dept_id)

        # Apply subject filter safely if student's department or cohort relates to subject
        if filters.get('subject_id'):
            try:
                sub_id = int(filters['subject_id'])
                participants = participants.filter(student__department__subjects__id=sub_id)
            except (ValueError, TypeError, Exception):
                pass

        participants = participants.select_related(
            'event',
            'student',
            'student__department',
            'student__class_section',
            'verified_by'
        ).order_by('usn')

        total_count = participants.count()

        metadata = {
            "Event Filter": event_name,
            "Total Participants": total_count,
            "Generated At": now_str,
        }
        if filters.get('semester'):
            metadata["Semester Filter"] = f"Semester {filters['semester']}"
        if filters.get('section_id'):
            sec = ClassSection.objects.filter(id=filters['section_id']).first()
            if sec:
                metadata["Section Filter"] = sec.display_name
        if filters.get('subject_id'):
            sub = Subject.objects.filter(id=filters['subject_id']).first()
            if sub:
                metadata["Subject Filter"] = f"{sub.code} - {sub.name}"

        headers = [
            "Event Code",
            "Event Title",
            "USN",
            "Participant Name",
            "Department",
            "Semester / Section",
            "Role",
            "Dates / Sessions",
            "Verification Status",
            "Verified By",
            "Match Status"
        ]
        rows = []
        for p in participants:
            stu_name = p.student.full_name if p.student else p.student_name_in_source
            stu_usn = p.student.usn if p.student else p.usn
            dept_code = p.student.department.code if (p.student and p.student.department) else "N/A"
            if p.student and p.student.class_section:
                cohort_str = f"Sem {p.student.class_section.semester}-{p.student.class_section.section}"
            elif p.student and p.student.semester:
                cohort_str = f"Sem {p.student.semester}"
            else:
                cohort_str = "N/A"

            date_info = p.participation_dates or (f"{p.event.start_date} to {p.event.end_date}" if p.event.start_date else "N/A")
            if p.sessions:
                date_info = f"{date_info} ({p.sessions})"

            verif_str = p.verified_by.username if p.verified_by else "Unverified"
            if p.verified_at:
                verif_str += f" on {p.verified_at.strftime('%Y-%m-%d')}"

            rows.append([
                p.event.code,
                p.event.name,
                stu_usn,
                stu_name,
                dept_code,
                cohort_str,
                p.participation_role or "Participant",
                date_info,
                p.get_verification_status_display(),
                verif_str,
                p.get_match_status_display(),
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_medical_application_status(user, filters, now_str):
        dept = user.department if user.department else Department.objects.first()
        med_docs = MedicalDocument.objects.filter(student__department=dept).select_related('student', 'ticket').order_by('-uploaded_at')

        title = f"Medical Benefit Application Status Report — {dept.code}"
        metadata = {
            "Department": dept.name,
            "Notice": "Strict Medical Privacy: Clinical diagnosis and prescription details are withheld.",
            "Total Documents": med_docs.count(),
            "Generated At": now_str,
        }
        headers = ["Document ID", "Ticket Number", "USN", "Student Name", "Document Type", "Version", "Verification Status", "Upload Date"]
        rows = []
        for d in med_docs:
            ticket_num = d.ticket.ticket_number if d.ticket else "N/A"
            rows.append([
                d.document_id,
                ticket_num,
                d.student.usn,
                d.student.full_name,
                d.document_type,
                f"v{d.version}",
                d.human_verification_status,
                d.uploaded_at.strftime('%Y-%m-%d'),
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_approval_history(user, filters, now_str):
        dept = user.department if user.department else Department.objects.first()
        timelines = TicketTimeline.objects.filter(
            ticket__student__department=dept
        ).select_related('ticket', 'ticket__student', 'actor').order_by('-created_at')[:150]

        title = f"Attendance Benefit Approval & Resolution Audit — {dept.code if dept else 'College-Wide'}"
        metadata = {
            "Department": dept.name if dept else "All",
            "Total Decision Actions": timelines.count(),
            "Generated At": now_str,
        }
        headers = ["Ticket ID", "USN", "Actor", "Role", "From Status", "To Status", "Action Timestamp", "Resolution Remarks"]
        rows = []
        for tl in timelines:
            actor_name = tl.actor.username if tl.actor else "System"
            actor_role = tl.actor.role if tl.actor else "System"
            rows.append([
                tl.ticket.ticket_number,
                tl.ticket.student.usn,
                actor_name,
                actor_role,
                tl.previous_status or "None",
                tl.new_status or "None",
                tl.created_at.strftime('%Y-%m-%d %H:%M'),
                tl.notes or "No notes recorded",
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_ticket_deadline(user, filters, now_str):
        dept = user.department if user.department else Department.objects.first()
        tickets = BenefitTicket.objects.filter(student__department=dept).select_related('student', 'category').order_by('-created_at')

        now = timezone.now()
        title = f"Benefit Ticket Deadline & Compliance Performance — {dept.code}"
        metadata = {
            "Department": dept.name,
            "Total Evaluated": tickets.count(),
            "Generated At": now_str,
        }
        headers = ["Ticket ID", "USN", "Category", "Event End Date", "Submission Date", "Configured Deadline", "Turnaround Status", "Current State"]
        rows = []
        for t in tickets:
            if t.calculated_deadline:
                is_overdue = t.calculated_deadline < now and t.status in [TicketStatus.SUBMITTED, TicketStatus.UNDER_REVIEW, TicketStatus.LECTURER_VERIFICATION, TicketStatus.AWAITING_HOD_APPROVAL]
                deadline_str = t.calculated_deadline.strftime('%Y-%m-%d %H:%M')
                turnaround = "OVERDUE" if is_overdue else "ON-TIME"
            else:
                deadline_str = "None"
                turnaround = "N/A"

            rows.append([
                t.ticket_number,
                t.student.usn,
                t.category.name if t.category else "Other",
                t.end_date.strftime('%Y-%m-%d'),
                t.created_at.strftime('%Y-%m-%d'),
                deadline_str,
                turnaround,
                t.status,
            ])
        return title, metadata, headers, rows

    @staticmethod
    def _build_audit_report(user, filters, now_str):
        audits = AuditLog.objects.all().select_related('user').order_by('-timestamp')[:200]
        dept_filter = filters.get('department_id')
        if dept_filter:
            audits = audits.filter(user__department_id=dept_filter)

        title = "AttendSync Institutional Security & Operational Audit Log"
        metadata = {
            "System Scope": "College-wide Audit Trail",
            "Records Retrieved": audits.count(),
            "Generated At": now_str,
        }
        headers = ["Timestamp", "User", "Role", "Action Performed", "IP Address", "Details"]
        rows = []
        for a in audits:
            uname = a.user.username if a.user else "Anonymous/System"
            urole = a.user.role if a.user else "System"
            rows.append([
                a.timestamp.strftime('%Y-%m-%d %H:%M:%S'),
                uname,
                urole,
                a.action,
                a.ip_address or "Internal",
                a.reason[:80],
            ])
        return title, metadata, headers, rows

    # -------------------------------------------------------------
    # Format Exporters (CSV, Excel, PDF)
    # -------------------------------------------------------------

    @staticmethod
    def export_csv(title, metadata, headers, rows):
        """
        Produces an RFC-4180 CSV with formula sanitization.
        """
        output = io.StringIO()
        writer = csv.writer(output)

        # Header comments
        writer.writerow([f"# {title}"])
        for k, v in metadata.items():
            writer.writerow([f"# {k}: {v}"])
        writer.writerow([])

        # Table header & rows
        writer.writerow([sanitize_cell(h) for h in headers])
        for r in rows:
            writer.writerow([sanitize_cell(val) for val in r])

        return output.getvalue().encode('utf-8')

    @staticmethod
    def export_excel(title, metadata, headers, rows):
        """
        Produces a formatted, styled Excel XLSX workbook with formula injection defense.
        """
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = title[:31].replace(':', '-').replace('/', '-')

        # Title styling
        ws.merge_cells('A1:G1')
        title_cell = ws['A1']
        title_cell.value = title
        title_cell.font = Font(name='Arial', size=14, bold=True, color='1E3A8A')
        title_cell.alignment = Alignment(horizontal='left', vertical='center')
        ws.row_dimensions[1].height = 28

        # Metadata Block
        cur_row = 3
        for k, v in metadata.items():
            ws.cell(row=cur_row, column=1, value=sanitize_cell(k)).font = Font(bold=True, size=10, color='4B5563')
            ws.cell(row=cur_row, column=2, value=sanitize_cell(v)).font = Font(size=10, color='111827')
            cur_row += 1
        cur_row += 1

        # Table Header Row
        header_fill = PatternFill(start_color='1E3A8A', end_color='1E3A8A', fill_type='solid')
        header_font = Font(name='Arial', size=10, bold=True, color='FFFFFF')
        header_align = Alignment(horizontal='center', vertical='center', wrap_text=True)
        thin_border = Border(
            left=Side(style='thin', color='D1D5DB'),
            right=Side(style='thin', color='D1D5DB'),
            top=Side(style='thin', color='D1D5DB'),
            bottom=Side(style='thin', color='D1D5DB')
        )

        for col_idx, h in enumerate(headers, 1):
            cell = ws.cell(row=cur_row, column=col_idx, value=sanitize_cell(h))
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = header_align
            cell.border = thin_border
        ws.row_dimensions[cur_row].height = 24
        cur_row += 1

        # Data Rows
        zebra_fill = PatternFill(start_color='F9FAFB', end_color='F9FAFB', fill_type='solid')
        if not rows:
            ws.row_dimensions[cur_row].height = 22
            cell = ws.cell(row=cur_row, column=1, value="No records found matching the specified report filters.")
            cell.font = Font(name='Arial', size=9, italic=True, color='6B7280')
            cur_row += 1
        else:
            for r_idx, row_data in enumerate(rows):
                is_zebra = (r_idx % 2 == 1)
                ws.row_dimensions[cur_row].height = 20
                for col_idx, val in enumerate(row_data, 1):
                    cell = ws.cell(row=cur_row, column=col_idx, value=sanitize_cell(val))
                    cell.font = Font(name='Arial', size=9, color='111827')
                    cell.border = thin_border
                    cell.alignment = Alignment(vertical='center')
                    if is_zebra:
                        cell.fill = zebra_fill
                cur_row += 1

        # Auto-adjust column widths
        for col in ws.columns:
            max_len = 0
            col_letter = get_column_letter(col[0].column)
            for cell in col:
                val = str(cell.value or '')
                if len(val) > max_len and len(val) < 60:
                    max_len = len(val)
            ws.column_dimensions[col_letter].width = max(max_len + 3, 12)

        output = io.BytesIO()
        wb.save(output)
        return output.getvalue()

    @staticmethod
    def export_pdf(title, metadata, headers, rows):
        """
        Produces a clean, typeset institutional PDF using PyMuPDF.
        Includes college masthead, metadata block, tabular presentation, page numbers, and confidentiality watermark.
        """
        doc = pymupdf.open()
        page_width, page_height = 595.3, 841.9  # Standard A4 Portrait
        margin_left = 36
        margin_top = 40
        margin_right = page_width - 36
        usable_width = margin_right - margin_left

        # Calculate column widths
        col_count = len(headers)
        col_width = usable_width / col_count

        page = doc.new_page(width=page_width, height=page_height)
        y = margin_top

        # Institutional Header
        page.draw_rect(pymupdf.Rect(margin_left, y, margin_right, y + 42), color=(0.12, 0.23, 0.54), fill=(0.95, 0.97, 1.0))
        page.insert_text(pymupdf.Point(margin_left + 10, y + 18), "ATTENDSYNC ACADEMIC & COMPLIANCE PORTAL", fontsize=11, fontname="hebo", color=(0.12, 0.23, 0.54))
        page.insert_text(pymupdf.Point(margin_left + 10, y + 32), "OFFICIAL INSTITUTIONAL REPORT & AUDIT RECORD", fontsize=8, fontname="cour", color=(0.3, 0.35, 0.45))
        y += 54

        # Title
        page.insert_text(pymupdf.Point(margin_left, y), title[:65], fontsize=13, fontname="hebo", color=(0.1, 0.1, 0.15))
        y += 18

        # Metadata box
        page.draw_line(pymupdf.Point(margin_left, y), pymupdf.Point(margin_right, y), color=(0.8, 0.82, 0.88), width=0.8)
        y += 10

        meta_y = y
        meta_items = list(metadata.items())
        for idx, (k, v) in enumerate(meta_items):
            x_pos = margin_left if idx % 2 == 0 else margin_left + (usable_width / 2)
            page.insert_text(pymupdf.Point(x_pos, meta_y), f"{k}: {v}"[:45], fontsize=8, fontname="hebo" if idx == 0 else "cour", color=(0.25, 0.3, 0.35))
            if idx % 2 == 1 or idx == len(meta_items) - 1:
                meta_y += 12
        y = meta_y + 10

        # Table Header
        page.draw_rect(pymupdf.Rect(margin_left, y, margin_right, y + 18), fill=(0.12, 0.23, 0.54))
        for idx, h in enumerate(headers):
            hx = margin_left + (idx * col_width) + 3
            page.insert_text(pymupdf.Point(hx, y + 12), str(h)[:15], fontsize=7.5, fontname="hebo", color=(1, 1, 1))
        y += 18

        # Data rows
        row_height = 14
        if not rows:
            page.draw_rect(pymupdf.Rect(margin_left, y, margin_right, y + 22), fill=(0.97, 0.98, 0.99))
            page.insert_text(pymupdf.Point(margin_left + 10, y + 14), "No records found matching the specified report filters.", fontsize=7.5, fontname="cour", color=(0.4, 0.45, 0.5))
            y += 22
        else:
            for r_idx, r in enumerate(rows):
                # Check if page overflow
                if y + row_height > page_height - 45:
                    # Add footer to current page
                    page.insert_text(pymupdf.Point(margin_left, page_height - 20), "AttendSync Certified System Export — Confidential Academic Document", fontsize=7, fontname="cour", color=(0.5, 0.5, 0.5))
                    # New page
                    page = doc.new_page(width=page_width, height=page_height)
                    y = margin_top

                    # Repeat Table Header on new page
                    page.draw_rect(pymupdf.Rect(margin_left, y, margin_right, y + 18), fill=(0.12, 0.23, 0.54))
                    for idx, h in enumerate(headers):
                        hx = margin_left + (idx * col_width) + 3
                        page.insert_text(pymupdf.Point(hx, y + 12), str(h)[:15], fontsize=7.5, fontname="hebo", color=(1, 1, 1))
                    y += 18

                # Alternating zebra fill
                if r_idx % 2 == 1:
                    page.draw_rect(pymupdf.Rect(margin_left, y, margin_right, y + row_height), fill=(0.97, 0.98, 0.99))

                # Draw cell text
                for idx, val in enumerate(r):
                    cx = margin_left + (idx * col_width) + 3
                    page.insert_text(pymupdf.Point(cx, y + 10), str(val)[:18], fontsize=7, fontname="cour", color=(0.1, 0.1, 0.15))
                y += row_height

        # Bottom footer on last page
        page.insert_text(pymupdf.Point(margin_left, page_height - 20), "AttendSync Certified System Export — Confidential Academic Document", fontsize=7, fontname="cour", color=(0.5, 0.5, 0.5))

        pdf_bytes = doc.tobytes()
        doc.close()
        return pdf_bytes
