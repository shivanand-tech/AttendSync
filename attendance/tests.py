import csv
import io
import openpyxl
from datetime import date, timedelta
from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from accounts.models import User, UserRole
from core.models import Department, AuditLog
from academic.models import (
    ClassSection, StudentProfile, LecturerProfile,
    Subject, SubjectAssignment, EnrollmentStatus
)
from attendance.models import (
    AdjustmentStatus, AttendanceCorrectionRequest, AttendanceEditLog,
    AttendancePolicy, AttendanceRecord, CalculationRule, ClassSession,
    CorrectionStatus, PhysicalAttendance, SessionStatus, SessionType
)
from attendance.services.calculator import AttendanceCalculatorService


class AttendanceCalculationEngineTests(TestCase):
    """
    Exhaustive tests for centralized AttendanceCalculatorService.
    Verifies physical vs adjusted math, weighted aggregation, 85% rule,
    recovery math, and what-if simulation.
    """
    def setUp(self):
        self.dept = Department.objects.create(name="Computer Science", code="CSE")
        self.section = ClassSection.objects.create(
            department=self.dept, semester=5, section="A", academic_year="2025-2026"
        )
        self.student_user = User.objects.create_user(
            username="1CS21CS001", password="SecurePass@123", role=UserRole.STUDENT,
            usn="1CS21CS001", full_name="Aarav Sharma", department=self.dept
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user, usn="1CS21CS001", full_name="Aarav Sharma",
            email="aarav@college.edu", department=self.dept, class_section=self.section,
            semester=5, section="A", academic_year="2025-2026"
        )
        self.lec_user = User.objects.create_user(
            username="prof_rajesh", password="SecurePass@123", role=UserRole.LECTURER,
            faculty_id="FAC-CSE-101", full_name="Prof. Rajesh", department=self.dept
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lec_user, faculty_id="FAC-CSE-101", full_name="Prof. Rajesh",
            email="rajesh@college.edu", department=self.dept
        )
        self.sub1 = Subject.objects.create(code="CS501", name="DBMS", department=self.dept, semester=5)
        self.sub2 = Subject.objects.create(code="CS502", name="Networks", department=self.dept, semester=5)

        self.policy = AttendancePolicy.objects.create(
            department=self.dept,
            min_attendance_pct=Decimal('85.00'),
            healthy_threshold=Decimal('90.00'),
            warning_threshold=Decimal('75.00'),
            od_calculation_rule=CalculationRule.COUNT_AS_PRESENT,
            medical_calculation_rule=CalculationRule.EXCLUDE_FROM_DENOMINATOR,
        )

    def test_pure_physical_attendance_calculation(self):
        """Physical attendance = Present / Conducted * 100."""
        # Create 10 sessions for sub1: 8 Present, 2 Absent
        for i in range(10):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub1, class_section=self.section,
                lecturer=self.lecturer, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=1, status=SessionStatus.CONDUCTED
            )
            phys = PhysicalAttendance.PRESENT if i < 8 else PhysicalAttendance.ABSENT
            AttendanceRecord.objects.create(session=sess, student=self.student, physical_status=phys)

        calc = AttendanceCalculatorService.calculate_subject_attendance(self.student, self.sub1, self.policy)
        self.assertEqual(calc['total_conducted'], 10)
        self.assertEqual(calc['physical_present'], 8)
        self.assertEqual(calc['physical_absent'], 2)
        self.assertEqual(calc['physical_percentage'], 80.0)
        self.assertTrue(calc['is_shortage'])  # 80.0 < 85.0%
        self.assertEqual(calc['status_band'], 'Warning')

    def test_weighted_overall_calculation_not_simple_average(self):
        """
        Overall attendance must be weighted aggregate across sessions,
        NOT a simple average of individual subject percentages.
        Sub1: 10 sessions, 10 attended = 100%
        Sub2: 2 sessions, 0 attended = 0%
        Simple avg = (100 + 0) / 2 = 50.0%
        Weighted aggregate = 10 / 12 = 83.33%
        """
        # Sub1: 10 sessions, 10 present
        for i in range(10):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub1, class_section=self.section,
                lecturer=self.lecturer, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=1, status=SessionStatus.CONDUCTED
            )
            AttendanceRecord.objects.create(session=sess, student=self.student, physical_status=PhysicalAttendance.PRESENT)

        # Sub2: 2 sessions, 0 present
        for i in range(2):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub2, class_section=self.section,
                lecturer=self.lecturer, date=date(2026, 11, 15) + timedelta(days=i),
                period_number=2, status=SessionStatus.CONDUCTED
            )
            AttendanceRecord.objects.create(session=sess, student=self.student, physical_status=PhysicalAttendance.ABSENT)

        overall = AttendanceCalculatorService.calculate_overall_attendance(self.student, self.policy)
        self.assertEqual(overall['total_conducted'], 12)
        self.assertEqual(overall['physical_present'], 10)
        # 10 / 12 = 83.33%, NOT 50.0%
        self.assertEqual(overall['physical_percentage'], 83.33)
        self.assertNotEqual(overall['physical_percentage'], 50.0)

    def test_od_calculation_rules(self):
        """Test COUNT_AS_PRESENT vs EXCLUDE_FROM_DENOMINATOR vs SEPARATE_ONLY for OD."""
        # 10 conducted: 7 Present, 3 Absent, of which 1 Absent is Approved OD
        for i in range(10):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub1, class_section=self.section,
                lecturer=self.lecturer, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=1, status=SessionStatus.CONDUCTED
            )
            phys = PhysicalAttendance.PRESENT if i < 7 else PhysicalAttendance.ABSENT
            adj = AdjustmentStatus.APPROVED_OD if i == 7 else AdjustmentStatus.NONE
            AttendanceRecord.objects.create(
                session=sess, student=self.student, physical_status=phys, adjustment_status=adj
            )

        # Rule 1: COUNT_AS_PRESENT -> (7 + 1) / 10 = 80.0%
        self.policy.od_calculation_rule = CalculationRule.COUNT_AS_PRESENT
        calc = AttendanceCalculatorService.calculate_subject_attendance(self.student, self.sub1, self.policy)
        self.assertEqual(calc['effective_percentage'], 80.0)

        # Rule 2: EXCLUDE_FROM_DENOMINATOR -> 7 / (10 - 1) = 7 / 9 = 77.78%
        self.policy.od_calculation_rule = CalculationRule.EXCLUDE_FROM_DENOMINATOR
        calc = AttendanceCalculatorService.calculate_subject_attendance(self.student, self.sub1, self.policy)
        self.assertEqual(calc['effective_percentage'], 77.78)

        # Rule 3: SEPARATE_ONLY -> 7 / 10 = 70.0% (effective == physical)
        self.policy.od_calculation_rule = CalculationRule.SEPARATE_ONLY
        calc = AttendanceCalculatorService.calculate_subject_attendance(self.student, self.sub1, self.policy)
        self.assertEqual(calc['effective_percentage'], 70.0)
        self.assertEqual(calc['approved_od'], 1)

    def test_medical_absence_exclusion_rule(self):
        """Test medical absence exclusion from denominator."""
        # 10 conducted: 8 Present, 2 Absent, 1 Absent is Excused Medical
        for i in range(10):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub1, class_section=self.section,
                lecturer=self.lecturer, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=1, status=SessionStatus.CONDUCTED
            )
            phys = PhysicalAttendance.PRESENT if i < 8 else PhysicalAttendance.ABSENT
            adj = AdjustmentStatus.EXCUSED_MEDICAL if i == 8 else AdjustmentStatus.NONE
            AttendanceRecord.objects.create(
                session=sess, student=self.student, physical_status=phys, adjustment_status=adj
            )

        # Medical rule: EXCLUDE_FROM_DENOMINATOR -> 8 / (10 - 1) = 8 / 9 = 88.89%
        self.policy.medical_calculation_rule = CalculationRule.EXCLUDE_FROM_DENOMINATOR
        calc = AttendanceCalculatorService.calculate_subject_attendance(self.student, self.sub1, self.policy)
        self.assertEqual(calc['effective_percentage'], 88.89)
        self.assertFalse(calc['is_shortage'])  # 88.89 >= 85.0%

    def test_classes_needed_and_margin_math(self):
        """Test classes needed to recover to 85% and missable margin math."""
        # Case A: Shortage. 20 conducted, 15 attended = 75.0%
        # Formula: ceil((0.85 * 20 - 15) / 0.15) = ceil((17 - 15) / 0.15) = ceil(2 / 0.15) = 14 classes
        needed_A, safe_A, impossible_A, text_A = AttendanceCalculatorService._calculate_classes_needed(
            present=15, conducted=20, target_pct=85.0
        )
        self.assertEqual(needed_A, 14)
        self.assertEqual(safe_A, 0)
        self.assertFalse(impossible_A)
        self.assertIn("14 consecutive classes", text_A)

        # Case B: Compliant. 20 conducted, 19 attended = 95.0%
        # Margin: floor((19 - 0.85 * 20) / 0.85) = floor((19 - 17) / 0.85) = floor(2.35) = 2 classes
        needed_B, safe_B, impossible_B, text_B = AttendanceCalculatorService._calculate_classes_needed(
            present=19, conducted=20, target_pct=85.0
        )
        self.assertEqual(needed_B, 0)
        self.assertEqual(safe_B, 2)
        self.assertIn("can safely miss up to 2", text_B)

        # Case C: Mathematically Impossible with planned total cap
        needed_C, safe_C, impossible_C, text_C = AttendanceCalculatorService._calculate_classes_needed(
            present=15, conducted=30, target_pct=85.0, planned_total_sessions=35
        )
        self.assertTrue(impossible_C)
        self.assertIn("Mathematically impossible", text_C)

    def test_what_if_simulator(self):
        """Test simulation projecting attendance when attending N and missing M classes."""
        # 10 conducted, 8 present = 80.0%
        for i in range(10):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub1, class_section=self.section,
                lecturer=self.lecturer, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=1, status=SessionStatus.CONDUCTED
            )
            phys = PhysicalAttendance.PRESENT if i < 8 else PhysicalAttendance.ABSENT
            AttendanceRecord.objects.create(session=sess, student=self.student, physical_status=phys)

        # Simulate attending 5 and missing 1 -> new conducted = 16, present = 13 -> 13 / 16 = 81.25%
        sim = AttendanceCalculatorService.simulate_what_if(self.student, additional_attended=5, additional_missed=1)
        self.assertEqual(sim['simulated_conducted'], 16)
        self.assertEqual(sim['simulated_present'], 13)
        self.assertEqual(sim['projected_percentage'], 81.25)
        self.assertEqual(sim['percentage_delta'], 1.25)
        self.assertFalse(sim['meets_85_threshold'])


class AttendanceModelAndIntegrityTests(TestCase):
    """
    Tests model integrity, unique constraints, and non-destructive adjustments.
    """
    def setUp(self):
        self.dept = Department.objects.create(name="Computer Science", code="CSE")
        self.section = ClassSection.objects.create(
            department=self.dept, semester=5, section="A", academic_year="2025-2026"
        )
        self.lec_user = User.objects.create_user(
            username="prof_rajesh", password="SecurePass@123", role=UserRole.LECTURER,
            faculty_id="FAC-CSE-101", full_name="Prof. Rajesh", department=self.dept
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lec_user, faculty_id="FAC-CSE-101", full_name="Prof. Rajesh",
            email="rajesh@college.edu", department=self.dept
        )
        self.sub = Subject.objects.create(code="CS501", name="DBMS", department=self.dept, semester=5)
        self.stu_user = User.objects.create_user(
            username="1CS21CS001", password="SecurePass@123", role=UserRole.STUDENT,
            usn="1CS21CS001", full_name="Aarav Sharma", department=self.dept
        )
        self.student = StudentProfile.objects.create(
            user=self.stu_user, usn="1CS21CS001", full_name="Aarav Sharma",
            email="aarav@college.edu", department=self.dept, class_section=self.section,
            semester=5, section="A", academic_year="2025-2026"
        )

    def test_duplicate_session_prevention(self):
        """Cannot create two sessions for same section, subject, date, and period."""
        ClassSession.objects.create(
            department=self.dept, subject=self.sub, class_section=self.section,
            lecturer=self.lecturer, date=date(2026, 11, 20), period_number=1
        )
        with self.assertRaises(Exception):
            ClassSession.objects.create(
                department=self.dept, subject=self.sub, class_section=self.section,
                lecturer=self.lecturer, date=date(2026, 11, 20), period_number=1
            )

    def test_duplicate_student_record_prevention(self):
        """Cannot create duplicate attendance record for the same student and session."""
        sess = ClassSession.objects.create(
            department=self.dept, subject=self.sub, class_section=self.section,
            lecturer=self.lecturer, date=date(2026, 11, 20), period_number=1
        )
        AttendanceRecord.objects.create(
            session=sess, student=self.student, physical_status=PhysicalAttendance.PRESENT
        )
        with self.assertRaises(Exception):
            AttendanceRecord.objects.create(
                session=sess, student=self.student, physical_status=PhysicalAttendance.ABSENT
            )

    def test_physical_attendance_never_overwritten_by_benefit(self):
        """Applying OD benefit must retain physical status as ABSENT."""
        sess = ClassSession.objects.create(
            department=self.dept, subject=self.sub, class_section=self.section,
            lecturer=self.lecturer, date=date(2026, 11, 20), period_number=1
        )
        record = AttendanceRecord.objects.create(
            session=sess, student=self.student, physical_status=PhysicalAttendance.ABSENT
        )
        # Apply OD benefit
        record.adjustment_status = AdjustmentStatus.APPROVED_OD
        record.adjustment_reason = "Hackathon"
        record.save()

        record.refresh_from_db()
        self.assertEqual(record.physical_status, PhysicalAttendance.ABSENT)
        self.assertEqual(record.adjustment_status, AdjustmentStatus.APPROVED_OD)


class AttendanceWorkflowAndSecurityTests(TestCase):
    """
    Tests RBAC, session conduction, correction request lifecycle, and HOD approvals.
    """
    def setUp(self):
        self.dept = Department.objects.create(name="Computer Science", code="CSE")
        self.section = ClassSection.objects.create(
            department=self.dept, semester=5, section="A", academic_year="2025-2026"
        )
        self.sub = Subject.objects.create(code="CS501", name="DBMS", department=self.dept, semester=5)

        # HOD
        self.hod_user = User.objects.create_user(
            username="hod_cse", password="SecurePass@123", role=UserRole.HOD,
            faculty_id="FAC-HOD-01", full_name="Dr. Sridhar", department=self.dept
        )
        # Lecturer
        self.lec_user = User.objects.create_user(
            username="prof_rajesh", password="SecurePass@123", role=UserRole.LECTURER,
            faculty_id="FAC-CSE-101", full_name="Prof. Rajesh", department=self.dept
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lec_user, faculty_id="FAC-CSE-101", full_name="Prof. Rajesh",
            email="rajesh@college.edu", department=self.dept
        )
        # Student
        self.stu_user = User.objects.create_user(
            username="1CS21CS001", password="SecurePass@123", role=UserRole.STUDENT,
            usn="1CS21CS001", full_name="Aarav Sharma", department=self.dept
        )
        self.student = StudentProfile.objects.create(
            user=self.stu_user, usn="1CS21CS001", full_name="Aarav Sharma",
            email="aarav@college.edu", department=self.dept, class_section=self.section,
            semester=5, section="A", academic_year="2025-2026"
        )
        # Assignment
        SubjectAssignment.objects.create(
            subject=self.sub, class_section=self.section, lecturer=self.lecturer,
            academic_year="2025-2026", assigned_by=self.hod_user
        )

    def test_student_cannot_create_or_mark_sessions(self):
        """Students are strictly forbidden from creating or marking attendance."""
        client = Client()
        client.login(username="1CS21CS001", password="SecurePass@123")

        resp1 = client.get(reverse('attendance:session_create'))
        self.assertEqual(resp1.status_code, 403)

        sess = ClassSession.objects.create(
            department=self.dept, subject=self.sub, class_section=self.section,
            lecturer=self.lecturer, date=date(2026, 11, 20), period_number=1
        )
        resp2 = client.get(reverse('attendance:mark_attendance', args=[sess.id]))
        self.assertEqual(resp2.status_code, 403)

    def test_lecturer_attendance_submission_workflow(self):
        """Lecturer marks attendance, saves draft, and submits final session."""
        client = Client()
        client.login(username="prof_rajesh", password="SecurePass@123")

        sess = ClassSession.objects.create(
            department=self.dept, subject=self.sub, class_section=self.section,
            lecturer=self.lecturer, date=date(2026, 11, 20), period_number=1,
            status=SessionStatus.DRAFT
        )

        # Submit attendance with student present
        resp = client.post(reverse('attendance:mark_attendance', args=[sess.id]), {
            f'status_{self.student.id}': PhysicalAttendance.PRESENT,
            'action': 'submit'
        }, follow=True)
        self.assertEqual(resp.status_code, 200)

        sess.refresh_from_db()
        self.assertEqual(sess.status, SessionStatus.CONDUCTED)

        record = AttendanceRecord.objects.get(session=sess, student=self.student)
        self.assertEqual(record.physical_status, PhysicalAttendance.PRESENT)

    def test_correction_request_and_hod_approval_workflow(self):
        """
        Lecturer requests correction -> HOD approves ->
        Record updated, AttendanceEditLog created, and AuditLog recorded.
        """
        sess = ClassSession.objects.create(
            department=self.dept, subject=self.sub, class_section=self.section,
            lecturer=self.lecturer, date=date(2026, 11, 20), period_number=1,
            status=SessionStatus.CONDUCTED
        )
        record = AttendanceRecord.objects.create(
            session=sess, student=self.student, physical_status=PhysicalAttendance.ABSENT
        )

        # 1. Lecturer requests correction
        lec_client = Client()
        lec_client.login(username="prof_rajesh", password="SecurePass@123")
        req_resp = lec_client.post(reverse('attendance:request_correction', args=[record.id]), {
            'requested_status': PhysicalAttendance.PRESENT,
            'reason': 'Student arrived with verified lab slip; clerical omission on roll call.'
        }, follow=True)
        self.assertEqual(req_resp.status_code, 200)

        corr = AttendanceCorrectionRequest.objects.get(record=record)
        self.assertEqual(corr.status, CorrectionStatus.PENDING)
        self.assertEqual(corr.requested_status, PhysicalAttendance.PRESENT)

        # 2. HOD approves correction
        hod_client = Client()
        hod_client.login(username="hod_cse", password="SecurePass@123")
        appr_resp = hod_client.post(reverse('attendance:hod_review_correction', args=[corr.id]), {
            'decision': 'APPROVE',
            'comments': 'Verified with lab logbook.'
        }, follow=True)
        self.assertEqual(appr_resp.status_code, 200)

        # 3. Verify record was updated to PRESENT
        record.refresh_from_db()
        self.assertEqual(record.physical_status, PhysicalAttendance.PRESENT)

        corr.refresh_from_db()
        self.assertEqual(corr.status, CorrectionStatus.APPROVED)

        # 4. Verify edit log exists
        edit_log = AttendanceEditLog.objects.filter(record=record).first()
        self.assertIsNotNone(edit_log)
        self.assertEqual(edit_log.previous_physical_status, PhysicalAttendance.ABSENT)
        self.assertEqual(edit_log.new_physical_status, PhysicalAttendance.PRESENT)
        self.assertEqual(edit_log.edited_by, self.hod_user)


class AttendanceReportingTests(TestCase):
    """
    Tests CSV and Excel export endpoints for shortage reports and section summaries.
    """
    def setUp(self):
        self.dept = Department.objects.create(name="Computer Science", code="CSE")
        self.section = ClassSection.objects.create(
            department=self.dept, semester=5, section="A", academic_year="2025-2026"
        )
        self.sub = Subject.objects.create(code="CS501", name="DBMS", department=self.dept, semester=5)
        self.hod_user = User.objects.create_user(
            username="hod_cse", password="SecurePass@123", role=UserRole.HOD,
            faculty_id="FAC-HOD-01", full_name="Dr. Sridhar", department=self.dept
        )
        self.stu_user = User.objects.create_user(
            username="1CS21CS001", password="SecurePass@123", role=UserRole.STUDENT,
            usn="1CS21CS001", full_name="Aarav Sharma", department=self.dept
        )
        self.student = StudentProfile.objects.create(
            user=self.stu_user, usn="1CS21CS001", full_name="Aarav Sharma",
            email="aarav@college.edu", department=self.dept, class_section=self.section,
            semester=5, section="A", academic_year="2025-2026"
        )
        self.lec_user = User.objects.create_user(
            username="prof_rajesh", password="SecurePass@123", role=UserRole.LECTURER,
            faculty_id="FAC-CSE-101", full_name="Prof. Rajesh", department=self.dept
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lec_user, faculty_id="FAC-CSE-101", full_name="Prof. Rajesh",
            email="rajesh@college.edu", department=self.dept
        )
        # Create 10 sessions with 50% attendance (shortage case)
        for i in range(10):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub, class_section=self.section,
                lecturer=self.lecturer, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=1, status=SessionStatus.CONDUCTED
            )
            phys = PhysicalAttendance.PRESENT if i < 5 else PhysicalAttendance.ABSENT
            AttendanceRecord.objects.create(session=sess, student=self.student, physical_status=phys)

    def test_shortage_report_csv_export(self):
        """Export shortage list generates valid CSV with deficit and classes needed."""
        client = Client()
        client.login(username="hod_cse", password="SecurePass@123")

        url = f"{reverse('attendance:export_report')}?type=SHORTAGE&format=CSV"
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'text/csv')
        self.assertIn('AttendSync_Shortage_Report_CSE', resp['Content-Disposition'])

        content = resp.content.decode('utf-8')
        reader = csv.reader(io.StringIO(content))
        rows = list(reader)
        self.assertGreater(len(rows), 1)  # Header + student row
        self.assertIn("USN", rows[0])
        self.assertIn("1CS21CS001", rows[1])

    def test_section_summary_excel_export(self):
        """Export section summary generates valid openpyxl Excel spreadsheet."""
        client = Client()
        client.login(username="hod_cse", password="SecurePass@123")

        url = f"{reverse('attendance:export_report')}?type=SECTION_SUMMARY&format=EXCEL"
        resp = client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertIn('spreadsheetml.sheet', resp['Content-Type'])

        wb = openpyxl.load_workbook(io.BytesIO(resp.content))
        self.assertIn("Attendance_Report", wb.sheetnames)
        ws = wb["Attendance_Report"]
        self.assertEqual(ws.cell(row=1, column=1).value, "USN")
        self.assertEqual(ws.cell(row=2, column=1).value, "1CS21CS001")


class AttendanceSecurityAndBoundaryTests(TestCase):
    """
    Comprehensive verification of student data isolation, 85% boundary precision,
    mandatory correction justification, and cross-department security barriers.
    """
    def setUp(self):
        # Dept 1 (CSE)
        self.dept1 = Department.objects.create(name="Computer Science", code="CSE")
        self.sec1 = ClassSection.objects.create(department=self.dept1, semester=5, section="A", academic_year="2025-2026")
        self.sub1 = Subject.objects.create(code="CS501", name="DBMS", department=self.dept1, semester=5)

        # Dept 2 (ECE)
        self.dept2 = Department.objects.create(name="Electronics", code="ECE")
        self.sec2 = ClassSection.objects.create(department=self.dept2, semester=5, section="A", academic_year="2025-2026")
        self.sub2 = Subject.objects.create(code="EC501", name="Signals", department=self.dept2, semester=5)

        # Student A (CSE)
        self.user_a = User.objects.create_user(
            username="1CS21CS001", password="SecurePass@123", role=UserRole.STUDENT,
            usn="1CS21CS001", full_name="Aarav Sharma", department=self.dept1
        )
        self.stu_a = StudentProfile.objects.create(
            user=self.user_a, usn="1CS21CS001", full_name="Aarav Sharma",
            email="aarav@college.edu", department=self.dept1, class_section=self.sec1,
            semester=5, section="A", academic_year="2025-2026"
        )

        # Student B (CSE)
        self.user_b = User.objects.create_user(
            username="1CS21CS002", password="SecurePass@123", role=UserRole.STUDENT,
            usn="1CS21CS002", full_name="Bhavana Gowda", department=self.dept1
        )
        self.stu_b = StudentProfile.objects.create(
            user=self.user_b, usn="1CS21CS002", full_name="Bhavana Gowda",
            email="bhavana@college.edu", department=self.dept1, class_section=self.sec1,
            semester=5, section="A", academic_year="2025-2026"
        )

        # Lecturer 1 (CSE)
        self.lec_user1 = User.objects.create_user(
            username="prof_rajesh", password="SecurePass@123", role=UserRole.LECTURER,
            faculty_id="FAC-CSE-101", full_name="Prof. Rajesh", department=self.dept1
        )
        self.lec1 = LecturerProfile.objects.create(
            user=self.lec_user1, faculty_id="FAC-CSE-101", full_name="Prof. Rajesh",
            email="rajesh@college.edu", department=self.dept1
        )

        # Lecturer 2 (ECE)
        self.lec_user2 = User.objects.create_user(
            username="prof_anand", password="SecurePass@123", role=UserRole.LECTURER,
            faculty_id="FAC-ECE-201", full_name="Prof. Anand", department=self.dept2
        )
        self.lec2 = LecturerProfile.objects.create(
            user=self.lec_user2, faculty_id="FAC-ECE-201", full_name="Prof. Anand",
            email="anand@college.edu", department=self.dept2
        )

        # HOD 1 (CSE)
        self.hod_user1 = User.objects.create_user(
            username="hod_cse", password="SecurePass@123", role=UserRole.HOD,
            faculty_id="FAC-HOD-01", full_name="Dr. Sridhar", department=self.dept1
        )

        # HOD 2 (ECE)
        self.hod_user2 = User.objects.create_user(
            username="hod_ece", password="SecurePass@123", role=UserRole.HOD,
            faculty_id="FAC-HOD-02", full_name="Dr. Verma", department=self.dept2
        )

        # Policy
        self.policy = AttendancePolicy.objects.create(
            department=self.dept1, min_attendance_pct=Decimal('85.00')
        )

    def test_student_data_isolation(self):
        """Student A cannot access or view Student B's attendance records."""
        client = Client()
        client.login(username="1CS21CS001", password="SecurePass@123")

        # 1. Main Student Dashboard only renders logged-in student's data
        resp = client.get(reverse('core:student_dashboard'))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "1CS21CS001")
        self.assertNotContains(resp, "1CS21CS002")

        # 2. Detailed Attendance Portal only renders logged-in student
        resp_att = client.get(reverse('attendance:student_dashboard'))
        self.assertEqual(resp_att.status_code, 200)
        self.assertContains(resp_att, "1CS21CS001")
        self.assertNotContains(resp_att, "1CS21CS002")

        # 3. Student profile endpoint only renders own profile
        resp_prof = client.get(reverse('academic:my_profile'))
        self.assertEqual(resp_prof.status_code, 200)
        self.assertContains(resp_prof, "1CS21CS001")
        self.assertNotContains(resp_prof, "1CS21CS002")

    def test_85_percent_strict_boundary_without_rounding_artifacts(self):
        """
        Boundary condition:
        A student with 84.99% must NOT be falsely marked compliant due to rounding.
        Exact 85.00% is compliant with safe margin 0.
        """
        # Conducted = 1000 sessions. Attended = 849. Ratio = 0.8490 (84.90%)
        # Should be strictly shortage.
        needed, safe, impossible, notes = AttendanceCalculatorService._calculate_classes_needed(
            present=849, conducted=1000, target_pct=85.0
        )
        self.assertGreater(needed, 0)
        self.assertEqual(safe, 0)

        # Exact 85.00%: Conducted = 100, Attended = 85 -> safe = 0, needed = 0
        needed_exact, safe_exact, imp_exact, notes_exact = AttendanceCalculatorService._calculate_classes_needed(
            present=85, conducted=100, target_pct=85.0
        )
        self.assertEqual(needed_exact, 0)
        self.assertEqual(safe_exact, 0)

        # Safe Margin: Conducted = 100, Attended = 90
        # Margin formula: floor((90 - 0.85 * 100) / 0.85) = floor(5 / 0.85) = floor(5.88) = 5 classes
        needed_safe, safe_margin, imp_safe, notes_safe = AttendanceCalculatorService._calculate_classes_needed(
            present=90, conducted=100, target_pct=85.0
        )
        self.assertEqual(needed_safe, 0)
        self.assertEqual(safe_margin, 5)

    def test_attendance_correction_requires_reason(self):
        """Submitting a correction request without a reason must fail validation."""
        sess = ClassSession.objects.create(
            department=self.dept1, subject=self.sub1, class_section=self.sec1,
            lecturer=self.lec1, date=date(2026, 11, 20), period_number=1,
            status=SessionStatus.CONDUCTED
        )
        record = AttendanceRecord.objects.create(
            session=sess, student=self.stu_a, physical_status=PhysicalAttendance.ABSENT
        )

        client = Client()
        client.login(username="prof_rajesh", password="SecurePass@123")

        # Post with empty reason
        resp = client.post(reverse('attendance:request_correction', args=[record.id]), {
            'requested_status': PhysicalAttendance.PRESENT,
            'reason': ''  # Missing reason
        })
        self.assertEqual(resp.status_code, 200)
        # Form has error, no request created
        self.assertEqual(AttendanceCorrectionRequest.objects.count(), 0)

    def test_cross_department_hod_approval_forbidden(self):
        """HOD of Department ECE cannot approve a correction request belonging to Department CSE."""
        sess = ClassSession.objects.create(
            department=self.dept1, subject=self.sub1, class_section=self.sec1,
            lecturer=self.lec1, date=date(2026, 11, 20), period_number=1,
            status=SessionStatus.CONDUCTED
        )
        record = AttendanceRecord.objects.create(
            session=sess, student=self.stu_a, physical_status=PhysicalAttendance.ABSENT
        )
        corr = AttendanceCorrectionRequest.objects.create(
            session=sess, student=self.stu_a, record=record, requested_by=self.lec_user1,
            previous_status=PhysicalAttendance.ABSENT, requested_status=PhysicalAttendance.PRESENT,
            reason="Clerical error", status=CorrectionStatus.PENDING
        )

        # Login as HOD 2 (ECE)
        client = Client()
        client.login(username="hod_ece", password="SecurePass@123")

        resp = client.post(reverse('attendance:hod_review_correction', args=[corr.id]), {
            'decision': 'APPROVE',
            'comments': 'Unauthorized cross-dept attempt'
        })
        # Must return 403 Forbidden
        self.assertEqual(resp.status_code, 403)

        # Record must NOT be modified
        record.refresh_from_db()
        self.assertEqual(record.physical_status, PhysicalAttendance.ABSENT)
        corr.refresh_from_db()
        self.assertEqual(corr.status, CorrectionStatus.PENDING)

    def test_lecturer_cannot_mark_unassigned_session(self):
        """Lecturer cannot mark attendance for a session belonging to another lecturer."""
        sess = ClassSession.objects.create(
            department=self.dept1, subject=self.sub1, class_section=self.sec1,
            lecturer=self.lec1, date=date(2026, 11, 20), period_number=1,
            status=SessionStatus.DRAFT
        )

        # Login as Lecturer 2 (unassigned)
        client = Client()
        client.login(username="prof_anand", password="SecurePass@123")

        resp = client.get(reverse('attendance:mark_attendance', args=[sess.id]))
        self.assertEqual(resp.status_code, 403)

    def test_dashboard_subject_totals_match_overall_totals(self):
        """
        Verifies end-to-end mathematical consistency on the dashboard:
        Sum of attended sessions across all subjects exactly equals overall attended.
        Sum of conducted sessions across all subjects exactly equals overall conducted.
        Zero discrepancy!
        """
        # Create sub2 in CSE
        sub2 = Subject.objects.create(code="CS502", name="Networks", department=self.dept1, semester=5)

        # Sub 1: 10 sessions, 8 present, 2 absent
        for i in range(10):
            s = ClassSession.objects.create(
                department=self.dept1, subject=self.sub1, class_section=self.sec1,
                lecturer=self.lec1, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=1, status=SessionStatus.CONDUCTED
            )
            AttendanceRecord.objects.create(
                session=s, student=self.stu_a,
                physical_status=PhysicalAttendance.PRESENT if i < 8 else PhysicalAttendance.ABSENT
            )

        # Sub 2: 15 sessions, 12 present, 3 absent
        for i in range(15):
            s = ClassSession.objects.create(
                department=self.dept1, subject=sub2, class_section=self.sec1,
                lecturer=self.lec1, date=date(2026, 11, 15) + timedelta(days=i),
                period_number=2, status=SessionStatus.CONDUCTED
            )
            AttendanceRecord.objects.create(
                session=s, student=self.stu_a,
                physical_status=PhysicalAttendance.PRESENT if i < 12 else PhysicalAttendance.ABSENT
            )

        # Calculate via centralized service
        overall = AttendanceCalculatorService.calculate_overall_attendance(self.stu_a, self.policy)

        sum_subject_attended = sum(s['physical_present'] for s in overall['subject_details'])
        sum_subject_conducted = sum(s['total_conducted'] for s in overall['subject_details'])
        sum_subject_absent = sum(s['physical_absent'] for s in overall['subject_details'])

        self.assertEqual(sum_subject_attended, 20)  # 8 + 12 = 20
        self.assertEqual(sum_subject_conducted, 25) # 10 + 15 = 25
        self.assertEqual(sum_subject_absent, 5)     # 2 + 3 = 5

        self.assertEqual(sum_subject_attended, overall['physical_present'])
        self.assertEqual(sum_subject_conducted, overall['total_conducted'])
        self.assertEqual(sum_subject_absent, overall['physical_absent'])
        self.assertEqual(overall['total_conducted'], overall['physical_present'] + overall['physical_absent'])

        # Now test via client GET on core:student_dashboard
        client = Client()
        client.login(username="1CS21CS001", password="SecurePass@123")
        resp = client.get(reverse('core:student_dashboard'))
        self.assertEqual(resp.status_code, 200)

        # Verify summary card displays exact 20 Attended and 5 Missed out of 25 Total
        self.assertContains(resp, "25")
        self.assertContains(resp, "20")
        self.assertContains(resp, "5")


class ShortageRosterDisplayAndFilterTests(TestCase):
    """
    Verifies that Attendance Shortage & Audit Desk (hod_attendance_dashboard)
    displays Student Name, USN, Department, Semester, Section, Attendance %,
    Shortage Status, and Action links accurately, and supports all filters.
    """

    def setUp(self):
        self.dept = Department.objects.create(name="Mechanical Engineering", code="ME")
        self.sec_5a = ClassSection.objects.create(
            department=self.dept, semester=5, section="A", academic_year="2025-2026"
        )
        self.sec_3b = ClassSection.objects.create(
            department=self.dept, semester=3, section="B", academic_year="2025-2026"
        )
        self.sub = Subject.objects.create(code="ME501", name="Thermodynamics", department=self.dept, semester=5)

        self.admin_user = User.objects.create_user(
            username="shortage_admin", password="SecurePass@123", role=UserRole.ADMIN
        )
        self.hod_user = User.objects.create_user(
            username="shortage_hod", password="SecurePass@123", role=UserRole.HOD,
            faculty_id="FAC-ME-HOD", full_name="Dr. Mech HOD", department=self.dept
        )
        self.lec_user = User.objects.create_user(
            username="shortage_lec", password="SecurePass@123", role=UserRole.LECTURER,
            faculty_id="FAC-ME-01", full_name="Prof. Mech", department=self.dept
        )
        self.lec = LecturerProfile.objects.create(
            user=self.lec_user, faculty_id="FAC-ME-01", full_name="Prof. Mech", department=self.dept
        )

        # Student 1: Shortage (60%)
        self.stu_short = StudentProfile.objects.create(
            usn="1ME22ME001", full_name="Kiran Deshmukh", email="kiran@college.edu",
            department=self.dept, class_section=self.sec_5a, semester=5, section="A"
        )
        # Student 2: Safe (90%)
        self.stu_safe = StudentProfile.objects.create(
            usn="1ME22ME002", full_name="Neha Kulkarni", email="neha@college.edu",
            department=self.dept, class_section=self.sec_5a, semester=5, section="A"
        )
        # Student 3: Shortage in Sem 3 Sec B (50%)
        self.stu_sem3 = StudentProfile.objects.create(
            usn="1ME23ME003", full_name="Rohan Verma", email="rohan@college.edu",
            department=self.dept, class_section=self.sec_3b, semester=3, section="B"
        )

        # 10 sessions for Sem 5 Sec A
        for i in range(10):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub, class_section=self.sec_5a,
                lecturer=self.lec, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=1, status=SessionStatus.CONDUCTED
            )
            AttendanceRecord.objects.create(
                session=sess, student=self.stu_short,
                physical_status=PhysicalAttendance.PRESENT if i < 6 else PhysicalAttendance.ABSENT
            )
            AttendanceRecord.objects.create(
                session=sess, student=self.stu_safe,
                physical_status=PhysicalAttendance.PRESENT if i < 9 else PhysicalAttendance.ABSENT
            )

        # 2 sessions for Sem 3 Sec B
        sub3 = Subject.objects.create(code="ME301", name="Fluid Mechanics", department=self.dept, semester=3)
        for i in range(2):
            sess3 = ClassSession.objects.create(
                department=self.dept, subject=sub3, class_section=self.sec_3b,
                lecturer=self.lec, date=date(2026, 11, 1) + timedelta(days=i),
                period_number=2, status=SessionStatus.CONDUCTED
            )
            AttendanceRecord.objects.create(
                session=sess3, student=self.stu_sem3,
                physical_status=PhysicalAttendance.PRESENT if i == 0 else PhysicalAttendance.ABSENT
            )

    def test_shortage_roster_displays_student_name_usn_and_details(self):
        """Shortage roster renders Student Name, USN, Dept, Semester, Section, % and excludes >=85%."""
        client = Client()
        client.login(username="shortage_hod", password="SecurePass@123")
        resp = client.get(reverse('attendance:hod_dashboard'))
        self.assertEqual(resp.status_code, 200)

        # Shortage students appear with full details
        self.assertContains(resp, "1ME22ME001")
        self.assertContains(resp, "Kiran Deshmukh")
        self.assertContains(resp, "60.0%")
        self.assertContains(resp, "1ME23ME003")
        self.assertContains(resp, "Rohan Verma")
        self.assertContains(resp, "50.0%")

        # Safe student (90%) does NOT appear in shortage roster
        self.assertNotContains(resp, "1ME22ME002")
        self.assertNotContains(resp, "Neha Kulkarni")

    def test_shortage_roster_filters_and_search_work(self):
        """Semester, section, subject, and search filters narrow the shortage roster accurately."""
        client = Client()
        client.login(username="shortage_admin", password="SecurePass@123")

        # Filter by semester 5
        resp_sem5 = client.get(reverse('attendance:hod_dashboard'), {'semester': '5'})
        self.assertEqual(resp_sem5.status_code, 200)
        self.assertContains(resp_sem5, "Kiran Deshmukh")
        self.assertNotContains(resp_sem5, "Rohan Verma")

        # Filter by search query USN
        resp_search = client.get(reverse('attendance:hod_dashboard'), {'q': '1ME23ME003'})
        self.assertEqual(resp_search.status_code, 200)
        self.assertContains(resp_search, "Rohan Verma")
        self.assertNotContains(resp_search, "Kiran Deshmukh")

        # Filter by subject ME501
        resp_sub = client.get(reverse('attendance:hod_dashboard'), {'subject': str(self.sub.id)})
        self.assertEqual(resp_sub.status_code, 200)
        self.assertContains(resp_sub, "Kiran Deshmukh")
        self.assertNotContains(resp_sub, "Rohan Verma")


class WhatIfSimulatorCalculationAndValidationTests(TestCase):
    """
    Tests What-If Attendance Simulator formulas, dynamic safe-miss margins,
    input validation, and student dashboard rendering.
    """

    def setUp(self):
        self.dept = Department.objects.create(name="Computer Science", code="CSE")
        self.sec = ClassSection.objects.create(
            department=self.dept, semester=5, section="A", academic_year="2025-2026"
        )
        self.sub = Subject.objects.create(code="CS501", name="Algorithms", department=self.dept, semester=5)
        self.lec_user = User.objects.create_user(
            username="sim_lec", password="SecurePass@123", role=UserRole.LECTURER,
            faculty_id="FAC-SIM-01", department=self.dept
        )
        self.lec = LecturerProfile.objects.create(
            user=self.lec_user, faculty_id="FAC-SIM-01", full_name="Prof. Sim", department=self.dept
        )
        self.stu_user_1 = User.objects.create_user(
            username="1CS22CS080", password="SecurePass@123", role=UserRole.STUDENT,
            usn="1CS22CS080", department=self.dept
        )
        self.stu_80 = StudentProfile.objects.create(
            user=self.stu_user_1, usn="1CS22CS080", full_name="Student 80",
            department=self.dept, class_section=self.sec, semester=5, section="A"
        )
        self.stu_user_2 = User.objects.create_user(
            username="1CS22CS090", password="SecurePass@123", role=UserRole.STUDENT,
            usn="1CS22CS090", department=self.dept
        )
        self.stu_90 = StudentProfile.objects.create(
            user=self.stu_user_2, usn="1CS22CS090", full_name="Student 90",
            department=self.dept, class_section=self.sec, semester=5, section="A"
        )

        # Create 100 conducted sessions: stu_80 has 80/100, stu_90 has 90/100
        for i in range(100):
            sess = ClassSession.objects.create(
                department=self.dept, subject=self.sub, class_section=self.sec,
                lecturer=self.lec, date=date(2026, 8, 1) + timedelta(days=i // 2),
                period_number=(i % 2) + 1, status=SessionStatus.CONDUCTED
            )
            AttendanceRecord.objects.create(
                session=sess, student=self.stu_80,
                physical_status=PhysicalAttendance.PRESENT if i < 80 else PhysicalAttendance.ABSENT
            )
            AttendanceRecord.objects.create(
                session=sess, student=self.stu_90,
                physical_status=PhysicalAttendance.PRESENT if i < 90 else PhysicalAttendance.ABSENT
            )

    def test_example_1_80_of_100_plus_10_att_5_miss(self):
        """Example 1: 80/100 + 10 attended + 5 missed -> 90/115 = 78.26% (Shortage)."""
        res = AttendanceCalculatorService.simulate_what_if(self.stu_80, 10, 5)
        self.assertEqual(res['projected_present'], 90)
        self.assertEqual(res['projected_conducted'], 115)
        self.assertEqual(res['projected_percentage'], 78.26)
        self.assertFalse(res['is_compliant'])
        self.assertEqual(res['status_label'], 'Attendance Shortage')
        self.assertEqual(res['max_safe_missed'], 0)

    def test_example_2_90_of_100_plus_10_att_0_miss(self):
        """Example 2: 90/100 + 10 attended + 0 missed -> 100/110 = 90.91% (Healthy)."""
        res = AttendanceCalculatorService.simulate_what_if(self.stu_90, 10, 0)
        self.assertEqual(res['projected_present'], 100)
        self.assertEqual(res['projected_conducted'], 110)
        self.assertEqual(res['projected_percentage'], 90.91)
        self.assertTrue(res['is_compliant'])
        self.assertEqual(res['status_label'], 'Healthy Attendance')
        # floor((100 / 0.85) - 110) = floor(117.647 - 110) = 7
        self.assertEqual(res['max_safe_missed'], 7)

    def test_example_3_90_of_100_plus_0_att_10_miss(self):
        """Example 3: 90/100 + 0 attended + 10 missed -> 90/110 = 81.82% (Shortage)."""
        res = AttendanceCalculatorService.simulate_what_if(self.stu_90, 0, 10)
        self.assertEqual(res['projected_present'], 90)
        self.assertEqual(res['projected_conducted'], 110)
        self.assertEqual(res['projected_percentage'], 81.82)
        self.assertFalse(res['is_compliant'])
        self.assertEqual(res['status_label'], 'Attendance Shortage')
        self.assertEqual(res['max_safe_missed'], 0)
        self.assertGreater(res['classes_needed'], 0)

    def test_both_inputs_zero_preserves_current_baseline(self):
        """Setting X=0, Y=0 returns exact current attendance and dynamic safe margin."""
        res = AttendanceCalculatorService.simulate_what_if(self.stu_90, 0, 0)
        self.assertEqual(res['projected_percentage'], 90.0)
        self.assertTrue(res['is_compliant'])
        # floor((90 / 0.85) - 100) = floor(105.882 - 100) = 5
        self.assertEqual(res['max_safe_missed'], 5)

    def test_meets_college_requirement_band_85_to_89(self):
        """85% to <90% returns 'Meets College Requirement' status."""
        # 90/100 + 0 attended + 5 missed = 90/105 = 85.71%
        res = AttendanceCalculatorService.simulate_what_if(self.stu_90, 0, 5)
        self.assertEqual(res['projected_percentage'], 85.71)
        self.assertTrue(res['is_compliant'])
        self.assertEqual(res['status_label'], 'Meets College Requirement')
        self.assertEqual(res['max_safe_missed'], 0)

    def test_invalid_inputs_rejected(self):
        """Negative, decimal, and boolean class counts raise ValueError."""
        with self.assertRaises(ValueError):
            AttendanceCalculatorService.simulate_what_if(self.stu_90, -1, 0)
        with self.assertRaises(ValueError):
            AttendanceCalculatorService.simulate_what_if(self.stu_90, 0, -3)
        with self.assertRaises(ValueError):
            AttendanceCalculatorService.simulate_what_if(self.stu_90, 2.5, 0)
        with self.assertRaises(ValueError):
            AttendanceCalculatorService.simulate_what_if(self.stu_90, True, 0)

    def test_student_dashboard_renders_valid_simulator_attributes(self):
        """Student dashboard renders simulator data-* attributes for each student's actual baseline."""
        client = Client()
        client.login(username="1CS22CS080", password="SecurePass@123")
        r1 = client.get(reverse('core:student_dashboard'))
        self.assertEqual(r1.status_code, 200)
        self.assertContains(r1, 'data-current-attended="80"')
        self.assertContains(r1, 'data-current-conducted="100"')

        client.login(username="1CS22CS090", password="SecurePass@123")
        r2 = client.get(reverse('core:student_dashboard'))
        self.assertEqual(r2.status_code, 200)
        self.assertContains(r2, 'data-current-attended="90"')
        self.assertContains(r2, 'data-current-conducted="100"')


