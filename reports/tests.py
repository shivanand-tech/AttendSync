import io
from datetime import date, timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone
import openpyxl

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
    AttendancePolicy,
    AttendanceRecord,
    ClassSession,
    PhysicalAttendance,
    SessionStatus,
    SessionType,
)
from attendance.services.calculator import AttendanceCalculatorService
from benefits.models import BenefitCategory, BenefitCategoryType, BenefitTicket, TicketStatus
from events.models import Event, EventImportBatch, EventParticipant
from medical.models import HumanVerificationStatus, MedicalDocument, MedicalDocumentType
from reports.models import ReportFormat, ReportLog, ReportType
from reports.services.analytics_service import AnalyticsService
from reports.services.report_generator import ReportGenerator, sanitize_cell


class Phase8AnalyticsAndReportingTests(TestCase):

    def setUp(self):
        # 1. Pilot Departments
        self.dept_cse = Department.objects.create(code='CSE', name='Computer Science and Engineering')
        self.dept_ece = Department.objects.create(code='ECE', name='Electronics and Communication')

        # 2. Users
        self.admin_user = User.objects.create_user(
            username='admin_test', email='admin@test.com', password='TestPassword@123',
            role=UserRole.ADMIN, full_name='System Admin'
        )
        self.hod_user = User.objects.create_user(
            username='hod_test', email='hod@test.com', password='TestPassword@123',
            role=UserRole.HOD, department=self.dept_cse, full_name='Dr. Alan HOD'
        )
        self.lecturer_user = User.objects.create_user(
            username='lecturer_test', email='lect@test.com', password='TestPassword@123',
            role=UserRole.LECTURER, department=self.dept_cse, full_name='Prof. Charles Lecturer'
        )
        self.student_user = User.objects.create_user(
            username='1CS21CS001', email='stu1@test.com', password='TestPassword@123',
            role=UserRole.STUDENT, department=self.dept_cse, full_name='Aarav Sharma'
        )
        self.student_user2 = User.objects.create_user(
            username='1CS21CS002', email='stu2@test.com', password='TestPassword@123',
            role=UserRole.STUDENT, department=self.dept_cse, full_name='Bhavana Rao'
        )
        self.coord_user = User.objects.create_user(
            username='coord_test', email='coord@test.com', password='TestPassword@123',
            role=UserRole.EVENT_COORDINATOR, full_name='Kavita Coordinator'
        )

        # 3. Academic Structure
        self.policy = AttendancePolicy.objects.create(
            department=self.dept_cse, min_attendance_pct=85.0
        )
        self.section_5a = ClassSection.objects.create(
            department=self.dept_cse, semester=5, section='A', academic_year='2025-2026'
        )
        self.student_profile = StudentProfile.objects.create(
            user=self.student_user, usn='1CS21CS001', full_name='Aarav Sharma',
            department=self.dept_cse, class_section=self.section_5a, semester=5, section='A',
            academic_year='2025-2026'
        )
        self.student_profile2 = StudentProfile.objects.create(
            user=self.student_user2, usn='1CS21CS002', full_name='Bhavana Rao',
            department=self.dept_cse, class_section=self.section_5a, semester=5, section='A',
            academic_year='2025-2026'
        )
        self.lecturer_profile = LecturerProfile.objects.create(
            user=self.lecturer_user, faculty_id='FAC-001', full_name='Prof. Charles Lecturer',
            department=self.dept_cse, designation='Assistant Professor'
        )
        self.subject_dbms = Subject.objects.create(
            code='21CS51', name='Database Management Systems', credits=4, semester=5, department=self.dept_cse
        )
        self.assignment = SubjectAssignment.objects.create(
            lecturer=self.lecturer_profile, subject=self.subject_dbms,
            class_section=self.section_5a, academic_year='2025-2026'
        )

        # 4. Sessions and Attendance Records
        today = timezone.now().date()
        for p in range(1, 11):
            sess = ClassSession.objects.create(
                department=self.dept_cse, subject=self.subject_dbms,
                class_section=self.section_5a, lecturer=self.lecturer_profile,
                date=today - timedelta(days=p), period_number=1,
                session_type=SessionType.REGULAR, status=SessionStatus.CONDUCTED,
            )
            # Student 1: 9 present, 1 OD benefit -> 100%
            AttendanceRecord.objects.create(
                session=sess, student=self.student_profile,
                physical_status=PhysicalAttendance.PRESENT if p < 10 else PhysicalAttendance.ABSENT,
                adjustment_status=AdjustmentStatus.APPROVED_OD if p == 10 else AdjustmentStatus.NONE,
            )
            # Student 2: 6 present, 4 absent -> 60% (Critical shortage < 75%)
            AttendanceRecord.objects.create(
                session=sess, student=self.student_profile2,
                physical_status=PhysicalAttendance.PRESENT if p <= 6 else PhysicalAttendance.ABSENT,
                adjustment_status=AdjustmentStatus.NONE,
            )

        # 5. Benefit Category & Tickets
        self.hackathon_cat = BenefitCategory.objects.create(
            name='Hackathon', code='HACKATHON', category_type=BenefitCategoryType.ON_DUTY, standard_deadline_days=3
        )
        self.medical_cat = BenefitCategory.objects.create(
            name='Medical Leave', code='MED_LEAVE', category_type=BenefitCategoryType.MEDICAL, standard_deadline_days=5
        )
        self.ticket1 = BenefitTicket.objects.create(
            ticket_number='ATD-2026-00001', student=self.student_profile,
            category=self.hackathon_cat, start_date=today - timedelta(days=5),
            end_date=today - timedelta(days=3), title='National Hackathon',
            description='National Hackathon', status=TicketStatus.APPROVED,
            calculated_deadline=timezone.now() + timedelta(days=5),
            declaration_confirmed=True
        )
        self.ticket2 = BenefitTicket.objects.create(
            ticket_number='ATD-2026-00002', student=self.student_profile2,
            category=self.medical_cat, start_date=today - timedelta(days=4),
            end_date=today - timedelta(days=2), title='Viral Fever',
            description='Viral Fever', status=TicketStatus.AWAITING_HOD_APPROVAL,
            calculated_deadline=timezone.now() + timedelta(days=5),
            declaration_confirmed=True
        )

        # 6. Event & Participant Records
        self.event1 = Event.objects.create(
            name="State Hackathon 2026",
            code="EVT-HACK26",
            organizer="Department Coding Club",
            institution="VTU Belagavi",
            start_date=today - timedelta(days=5),
            end_date=today - timedelta(days=3),
            created_by=self.admin_user
        )
        self.participant1 = EventParticipant.objects.create(
            event=self.event1,
            student=self.student_profile,
            usn="1CS21CS001",
            student_name_in_source="Aarav Sharma",
            participation_role="Team Lead",
            participation_dates=f"{today - timedelta(days=5)} to {today - timedelta(days=3)}",
            sessions="Full Day",
            verification_status="VERIFIED",
            verified_by=self.coord_user,
            verified_at=timezone.now()
        )

    # -----------------------------------------------------------------
    # Analytics Service Tests
    # -----------------------------------------------------------------

    def test_student_analytics_calculation(self):
        """Verifies student analytics service produces accurate monthly trend and subject metrics."""
        today = timezone.now().date()
        expected_months = list(dict.fromkeys(
            (today - timedelta(days=p)).strftime('%b %Y')
            for p in range(10, 0, -1)
        ))
        analytics = AnalyticsService.get_student_analytics(self.student_profile)
        self.assertIn('overall', analytics)
        self.assertIn('monthly_trend', analytics)
        self.assertIn('subject_comparison', analytics)
        self.assertEqual(analytics['overall_percentage'], 100.0)
        self.assertEqual(analytics['monthly_trend']['labels'], expected_months)
        self.assertEqual(analytics['monthly_trend']['data'], [100.0] * len(expected_months))
        self.assertEqual(analytics['subject_comparison']['labels'][0], '21CS51')

    def test_lecturer_analytics_calculation(self):
        """Verifies lecturer analytics calculates subject averages, low attendance counts, and workload."""
        analytics = AnalyticsService.get_lecturer_analytics(self.lecturer_profile)
        self.assertEqual(len(analytics['subject_stats']), 1)
        stat = analytics['subject_stats'][0]
        self.assertEqual(stat['subject_code'], '21CS51')
        self.assertEqual(stat['total_sessions'], 10)
        self.assertEqual(stat['total_students'], 2)
        # Student 2 is at 60%, which is critical shortage (<75%)
        self.assertEqual(stat['critical_count'], 1)
        self.assertIn('pending_workload', analytics)

    def test_hod_analytics_calculation_and_distribution(self):
        """Verifies HOD analytics calculates safe vs shortage vs critical student distribution."""
        analytics = AnalyticsService.get_hod_analytics(self.dept_cse)
        dist = analytics['distribution']
        self.assertEqual(dist['safe_count'], 1)       # Student 1 is 100%
        self.assertEqual(dist['shortage_count'], 0)   # 75-84.99%
        self.assertEqual(dist['critical_count'], 1)   # Student 2 is 60% (< 75%)
        self.assertEqual(analytics['total_students'], 2)
        self.assertEqual(analytics['dept_avg_pct'], 80.0) # (100 + 60) / 2 = 80.0%

    def test_admin_analytics_metrics(self):
        """Verifies Admin analytics aggregates user counts and cross-department benchmarks."""
        analytics = AnalyticsService.get_admin_analytics()
        self.assertGreaterEqual(analytics['total_users'], 6)
        self.assertEqual(analytics['role_counts']['students'], 2)
        self.assertEqual(analytics['role_counts']['lecturers'], 1)
        self.assertEqual(analytics['role_counts']['hods'], 1)
        self.assertIn('CSE', analytics['department_comparison']['labels'])

    def test_coordinator_analytics(self):
        """Verifies Coordinator analytics returns real database records and match metrics."""
        analytics = AnalyticsService.get_coordinator_analytics(self.coord_user)
        self.assertIn('total_events', analytics)
        self.assertIn('total_batches', analytics)
        self.assertIn('metrics', analytics)

    # -----------------------------------------------------------------
    # Report Generator Tests (PDF, Excel, CSV)
    # -----------------------------------------------------------------

    def test_generate_student_attendance_pdf(self):
        """Verifies generating student attendance PDF creates valid PyMuPDF bytes."""
        title, meta, headers, rows = ReportGenerator.get_report_data(
            ReportType.STUDENT_ATTENDANCE, self.student_user, {'student_id': self.student_profile.id}
        )
        pdf_bytes = ReportGenerator.export_pdf(title, meta, headers, rows)
        self.assertTrue(len(pdf_bytes) > 0)
        self.assertTrue(pdf_bytes.startswith(b'%PDF'))

    def test_generate_student_attendance_excel(self):
        """Verifies generating student attendance Excel produces valid XLSX workbook."""
        title, meta, headers, rows = ReportGenerator.get_report_data(
            ReportType.STUDENT_ATTENDANCE, self.student_user, {'student_id': self.student_profile.id}
        )
        xlsx_bytes = ReportGenerator.export_excel(title, meta, headers, rows)
        self.assertTrue(len(xlsx_bytes) > 0)
        wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes))
        self.assertTrue(len(wb.sheetnames) > 0)

    def test_generate_student_attendance_csv(self):
        """Verifies generating student attendance CSV produces RFC-4180 text."""
        title, meta, headers, rows = ReportGenerator.get_report_data(
            ReportType.STUDENT_ATTENDANCE, self.student_user, {'student_id': self.student_profile.id}
        )
        csv_bytes = ReportGenerator.export_csv(title, meta, headers, rows)
        self.assertTrue(len(csv_bytes) > 0)
        csv_str = csv_bytes.decode('utf-8')
        self.assertIn('21CS51', csv_str)
        self.assertIn('100.0%', csv_str)

    def test_formula_injection_defense(self):
        """Verifies formula trigger characters (=, +, -, @, \\t, \\r) are prepended with quote."""
        self.assertEqual(sanitize_cell("=1+1"), "'=1+1")
        self.assertEqual(sanitize_cell("+cmd"), "'+cmd")
        self.assertEqual(sanitize_cell("-exec"), "'-exec")
        self.assertEqual(sanitize_cell("@SUM(A1)"), "'@SUM(A1)")
        self.assertEqual(sanitize_cell("Normal Text"), "Normal Text")

    def test_medical_privacy_in_reports(self):
        """Verifies sensitive clinical diagnosis and doctor notes are withheld from medical reports."""
        title, meta, headers, rows = ReportGenerator.get_report_data(
            ReportType.MEDICAL_APPLICATION_STATUS, self.hod_user, {}
        )
        self.assertNotIn('Diagnosis', headers)
        self.assertNotIn('Prescription', headers)
        self.assertNotIn('Medicine', headers)
        self.assertIn('Strict Medical Privacy', meta.get('Notice', ''))

    # -----------------------------------------------------------------
    # RBAC & Report Security Tests
    # -----------------------------------------------------------------

    def test_student_can_export_own_report(self):
        """Student can successfully download own attendance report."""
        self.client.login(username='1CS21CS001', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {'report_type': 'STUDENT_ATTENDANCE', 'format': 'PDF'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_student_blocked_from_department_report(self):
        """Student attempting to download department attendance report receives 403 Forbidden."""
        self.client.login(username='1CS21CS001', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {'report_type': 'DEPARTMENT_ATTENDANCE', 'format': 'PDF'})
        self.assertEqual(resp.status_code, 403)

    def test_student_cannot_spoof_other_student_id(self):
        """Student passing student_id of another student is strictly constrained to own profile."""
        self.client.login(username='1CS21CS001', password='TestPassword@123')
        # Attempt to export student 2's report
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE', 'student_id': self.student_profile2.id, 'format': 'CSV'
        })
        self.assertEqual(resp.status_code, 200)
        # Content must belong to student 1 (1CS21CS001), not student 2
        csv_str = resp.content.decode('utf-8')
        self.assertIn('1CS21CS001', csv_str)
        self.assertNotIn('1CS21CS002', csv_str)

    def test_lecturer_blocked_from_unassigned_subject(self):
        """Lecturer attempting to export an unassigned subject receives 403 Forbidden."""
        subj_ece = Subject.objects.create(code='21EC51', name='Analog Circuits', credits=4, semester=5, department=self.dept_ece)
        self.client.login(username='lecturer_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'SUBJECT_ATTENDANCE', 'subject_id': subj_ece.id, 'format': 'PDF'
        })
        self.assertEqual(resp.status_code, 403)

    def test_coordinator_blocked_from_academic_reports(self):
        """Event Coordinator attempting academic attendance export receives 403 Forbidden."""
        self.client.login(username='coord_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {'report_type': 'DEPARTMENT_ATTENDANCE', 'format': 'PDF'})
        self.assertEqual(resp.status_code, 403)

    def test_hod_can_export_department_reports(self):
        """HOD can export department attendance, low attendance, and benefit reports."""
        self.client.login(username='hod_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {'report_type': 'DEPARTMENT_ATTENDANCE', 'format': 'PDF'})
        self.assertEqual(resp.status_code, 200)

    def test_admin_can_export_audit_report(self):
        """Admin can export system & integrity audit report."""
        self.client.login(username='admin_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {'report_type': 'AUDIT_REPORT', 'format': 'CSV'})
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'text/csv')

    def test_report_audit_log_created_and_immutable(self):
        """Exporting a report creates an immutable ReportLog entry that cannot be edited or deleted."""
        self.client.login(username='admin_test', password='TestPassword@123')
        self.client.get(reverse('reports:export'), {'report_type': 'DEPARTMENT_ATTENDANCE', 'format': 'PDF'})
        log = ReportLog.objects.first()
        self.assertIsNotNone(log)
        self.assertEqual(log.report_type, 'DEPARTMENT_ATTENDANCE')

        # Immutability check
        with self.assertRaises(ValueError):
            log.row_count = 999
            log.save()

        with self.assertRaises(ValueError):
            log.delete()

    def test_analytics_api_endpoint(self):
        """Verifies JSON analytics API returns structured metrics for interactive dashboard charts."""
        self.client.login(username='hod_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:analytics_api'), {'scope': 'hod'})
        self.assertEqual(resp.status_code, 200)
        json_data = resp.json()
        self.assertIn('distribution', json_data)
        self.assertIn('charts', json_data)
        self.assertEqual(json_data['distribution']['safe_count'], 1)
        self.assertEqual(json_data['distribution']['critical_count'], 1)

    # -----------------------------------------------------------------
    # Event Participation & Comprehensive Report Export Tests
    # -----------------------------------------------------------------

    def test_event_participation_pdf_export_success(self):
        """Task 7.1: Verifies Event Participation PDF export generates valid PDF bytes with event data."""
        self.client.login(username='hod_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'EVENT_PARTICIPATION',
            'event_id': str(self.event1.id),
            'format': 'PDF'
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        self.assertTrue(resp.content.startswith(b'%PDF'))
        self.assertIn('attendsync_event_participation', resp['Content-Disposition'])

    def test_event_participation_excel_export_success(self):
        """Task 7.2: Verifies Event Participation Excel export produces valid XLSX workbook."""
        self.client.login(username='hod_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'EVENT_PARTICIPATION',
            'event_id': str(self.event1.id),
            'format': 'EXCEL'
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
        wb = openpyxl.load_workbook(io.BytesIO(resp.content))
        ws = wb.active
        # Check cell values
        found_usn = any(self.student_profile.usn in str(cell.value) for row in ws.rows for cell in row)
        self.assertTrue(found_usn)

    def test_event_participation_empty_participant_list(self):
        """Task 7.3: Verifies empty event participant list exports successfully without crashing."""
        empty_event = Event.objects.create(
            name="Empty Symposium",
            code="EVT-EMPTY01",
            organizer="Science Dept",
            institution="VTU",
            start_date=timezone.now().date(),
            end_date=timezone.now().date(),
            created_by=self.admin_user
        )
        self.client.login(username='hod_test', password='TestPassword@123')
        # Test PDF export
        resp_pdf = self.client.get(reverse('reports:export'), {
            'report_type': 'EVENT_PARTICIPATION',
            'event_id': str(empty_event.id),
            'format': 'PDF'
        })
        self.assertEqual(resp_pdf.status_code, 200)
        self.assertTrue(resp_pdf.content.startswith(b'%PDF'))

        # Test Excel export
        resp_excel = self.client.get(reverse('reports:export'), {
            'report_type': 'EVENT_PARTICIPATION',
            'event_id': str(empty_event.id),
            'format': 'EXCEL'
        })
        self.assertEqual(resp_excel.status_code, 200)

    def test_event_participation_invalid_event_id(self):
        """Task 7.4: Verifies an invalid or non-existent event_id is handled safely without crashing."""
        self.client.login(username='hod_test', password='TestPassword@123')
        # Non-existent UUID
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'EVENT_PARTICIPATION',
            'event_id': '00000000-0000-0000-0000-000000000000',
            'format': 'PDF'
        })
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.content.startswith(b'%PDF'))

        # Malformed non-UUID string
        resp2 = self.client.get(reverse('reports:export'), {
            'report_type': 'EVENT_PARTICIPATION',
            'event_id': 'invalid-uuid-string',
            'format': 'EXCEL'
        })
        self.assertEqual(resp2.status_code, 200)

    def test_event_participation_valid_event_id_retrieval(self):
        """Task 7.5: Verifies data retrieval when querying a valid event."""
        title, meta, headers, rows = ReportGenerator.get_report_data(
            ReportType.EVENT_PARTICIPATION, self.hod_user, {'event_id': str(self.event1.id)}
        )
        self.assertIn(self.event1.name, title)
        self.assertEqual(meta['Total Participants'], 1)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][0], self.event1.code)
        self.assertEqual(rows[0][2], self.student_profile.usn)

    def test_event_participation_student_relationship_retrieval(self):
        """Task 7.6: Verifies linked student relationship fields (USN, name, department, cohort) are correctly retrieved."""
        title, meta, headers, rows = ReportGenerator.get_report_data(
            ReportType.EVENT_PARTICIPATION, self.hod_user, {'event_id': str(self.event1.id)}
        )
        row = rows[0]
        # Row layout: [Event Code, Event Title, USN, Name, Dept, Cohort, Role, Dates, Status, Verifier, Match]
        self.assertEqual(row[2], self.student_profile.usn)
        self.assertEqual(row[3], self.student_profile.full_name)
        self.assertEqual(row[4], self.dept_cse.code)
        self.assertIn("Sem 5", row[5])
        self.assertEqual(row[6], "Team Lead")

    def test_event_participation_semester_and_section_filters(self):
        """Task 7.7: Verifies filtering participants by semester and section."""
        # Query for semester 5 (matches student 1)
        title, meta, headers, rows = ReportGenerator.get_report_data(
            ReportType.EVENT_PARTICIPATION, self.hod_user, {
                'event_id': str(self.event1.id),
                'semester': 5,
                'section_id': self.section_5a.id
            }
        )
        self.assertEqual(len(rows), 1)

        # Query for semester 2 (no participants enrolled in semester 2)
        title2, meta2, headers2, rows2 = ReportGenerator.get_report_data(
            ReportType.EVENT_PARTICIPATION, self.hod_user, {
                'event_id': str(self.event1.id),
                'semester': 2
            }
        )
        self.assertEqual(len(rows2), 0)

    def test_event_participation_subject_filter_safe_handling(self):
        """Task 7.8: Verifies arbitrary subject filter does not cause an unhandled crash."""
        self.client.login(username='hod_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'EVENT_PARTICIPATION',
            'event_id': str(self.event1.id),
            'subject_id': self.subject_dbms.id,
            'format': 'PDF'
        })
        self.assertEqual(resp.status_code, 200)

    def test_event_participation_unauthorized_student_access(self):
        """Task 7.9: Verifies student role is forbidden (403) from generating event participation reports."""
        self.client.login(username='1CS21CS001', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'EVENT_PARTICIPATION',
            'format': 'PDF'
        })
        self.assertEqual(resp.status_code, 403)

    def test_all_existing_report_types_generation_integrity(self):
        """Task 7.10: Verifies all 12 ReportType options generate valid data without FieldError or AttributeError."""
        for rt in ReportType.values:
            title, meta, headers, rows = ReportGenerator.get_report_data(
                rt, self.admin_user, {
                    'semester': 5,
                    'section_id': self.section_5a.id,
                    'subject_id': self.subject_dbms.id,
                    'threshold': 85.0
                }
            )
            self.assertTrue(len(title) > 0, f"Report {rt} returned empty title")
            self.assertTrue(len(headers) > 0, f"Report {rt} returned empty headers")
            self.assertIsInstance(rows, list, f"Report {rt} rows must be a list")

    # -----------------------------------------------------------------
    # Student Attendance PDF Download Permission Tests (HOD/Admin/Lecturer/Student)
    # -----------------------------------------------------------------

    def test_hod_can_download_own_department_student_pdf(self):
        """HOD of CSE can download attendance PDF for a CSE student."""
        self.client.login(username='hod_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE',
            'student_id': self.student_profile.id,
            'format': 'PDF',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')
        self.assertTrue(resp.content.startswith(b'%PDF'))

    def test_hod_cannot_download_other_department_student_pdf(self):
        """HOD of CSE is denied (403) when requesting an ECE student's attendance PDF."""
        sec_ece = ClassSection.objects.create(department=self.dept_ece, semester=5, section='A', academic_year='2025-2026')
        ece_stu = StudentProfile.objects.create(
            usn='1EC21EC001', full_name='ECE Student', department=self.dept_ece,
            class_section=sec_ece, semester=5, section='A'
        )
        self.client.login(username='hod_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE',
            'student_id': ece_stu.id,
            'format': 'PDF',
        })
        self.assertEqual(resp.status_code, 403)

    def test_other_department_hod_can_download_own_department_student_pdf(self):
        """HOD of ECE can download attendance PDF for an ECE student."""
        hod_ece = User.objects.create_user(
            username='hod_ece_test', password='TestPassword@123',
            role=UserRole.HOD, department=self.dept_ece, full_name='Dr. ECE HOD'
        )
        sec_ece = ClassSection.objects.create(department=self.dept_ece, semester=5, section='A', academic_year='2025-2026')
        ece_stu = StudentProfile.objects.create(
            usn='1EC21EC002', full_name='ECE Student 2', department=self.dept_ece,
            class_section=sec_ece, semester=5, section='A'
        )
        self.client.login(username='hod_ece_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE',
            'student_id': ece_stu.id,
            'format': 'PDF',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_admin_can_download_student_attendance_pdf(self):
        """Admin retains authorized access to download student attendance PDF."""
        self.client.login(username='admin_test', password='TestPassword@123')
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE',
            'student_id': self.student_profile.id,
            'format': 'PDF',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_lecturer_can_download_assigned_class_student_pdf_and_blocked_otherwise(self):
        """Lecturer can download PDF for student in assigned class, and gets 403 for unassigned class."""
        self.client.login(username='lecturer_test', password='TestPassword@123')
        resp_ok = self.client.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE',
            'student_id': self.student_profile.id,
            'format': 'PDF',
        })
        self.assertEqual(resp_ok.status_code, 200)

        sec_ece = ClassSection.objects.create(department=self.dept_ece, semester=5, section='A', academic_year='2025-2026')
        other_stu = StudentProfile.objects.create(
            usn='1EC21EC003', full_name='Unassigned Student', department=self.dept_ece,
            class_section=sec_ece, semester=5, section='A'
        )
        resp_denied = self.client.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE',
            'student_id': other_stu.id,
            'format': 'PDF',
        })
        self.assertEqual(resp_denied.status_code, 403)

    def test_unauthenticated_user_redirected_from_pdf_export(self):
        """Unauthenticated user attempting to download PDF is redirected to login."""
        self.client.logout()
        resp = self.client.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE',
            'student_id': self.student_profile.id,
            'format': 'PDF',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/auth/login/', resp['Location'])


