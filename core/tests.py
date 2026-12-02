import datetime
import uuid
from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.cache import cache

from core.models import Department, AuditLog
from core.services import log_audit
from accounts.models import User, UserRole
from accounts.rate_limit import record_failed_attempt, is_rate_limited, clear_failed_attempts
from academic.models import StudentProfile, LecturerProfile, Subject, ClassSection, SubjectAssignment
from attendance.models import (
    ClassSession, AttendanceRecord, AttendancePolicy,
    SessionStatus, PhysicalAttendance, AdjustmentStatus, CalculationRule
)
from attendance.services.calculator import AttendanceCalculatorService
from benefits.models import (
    BenefitCategory, BenefitCategoryType, BenefitTicket,
    TicketStatus, TicketDocument, AttendanceAdjustment
)
from medical.models import MedicalDocument, HumanVerificationStatus
from integrity.services.certificate_service import generate_verification_code


class DepartmentModelTests(TestCase):
    def test_department_creation_and_normalization(self):
        """Department code should be automatically uppercase trimmed."""
        dept = Department.objects.create(
            name="Information Science & Engineering",
            code="  ise  "
        )
        self.assertEqual(dept.code, "ISE")
        self.assertTrue(dept.is_active)
        self.assertIn("Information Science", str(dept))

    def test_department_unique_code(self):
        """Duplicate department codes should raise IntegrityError."""
        Department.objects.create(name="Civil Eng", code="CIVIL")
        with self.assertRaises(Exception):
            Department.objects.create(name="Civil Duplicate", code="CIVIL")


class AuditLoggingAndImmutabilityTests(TestCase):
    def test_audit_logging_service_and_sanitization(self):
        """Audit logging should sanitize sensitive keywords from metadata."""
        log_audit(
            action="SECURITY_CHECK",
            reason="Test sanitation",
            metadata={
                "password": "secret_plain_pass",
                "auth_token": "secret_token_12345",
                "safe_field": "public_data"
            }
        )
        log = AuditLog.objects.filter(action="SECURITY_CHECK").first()
        self.assertIsNotNone(log)
        self.assertEqual(log.metadata["password"], "[REDACTED]")
        self.assertEqual(log.metadata["safe_field"], "public_data")

    def test_audit_log_deletion_is_strictly_forbidden(self):
        """AuditLog records are append-only; calling delete() must raise PermissionError."""
        log = AuditLog.objects.create(
            action="SECURITY_TEST_DELETE",
            reason="Attempting unauthorized deletion"
        )
        with self.assertRaises(PermissionError):
            log.delete()
        # Verify it still exists in the database
        self.assertTrue(AuditLog.objects.filter(pk=log.pk).exists())

    def test_audit_log_update_is_strictly_forbidden(self):
        """AuditLog records cannot be modified after creation; save() must raise PermissionError."""
        log = AuditLog.objects.create(
            action="SECURITY_TEST_UPDATE",
            reason="Original audit message"
        )
        log.reason = "Tampered message attempting modification"
        with self.assertRaises(PermissionError):
            log.save()


class HealthCheckEndpointTests(TestCase):
    def test_health_check_returns_200_json(self):
        """Health check endpoint at /health/ must return 200 OK and healthy database status."""
        client = Client()
        response = client.get('/health/')
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data.get('status'), 'ok')
        self.assertEqual(data.get('database'), 'healthy')
        self.assertEqual(data.get('system'), 'AttendSync')


class SecurityIDORAndRoleAccessTests(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="Computer Science", code="CSE")
        self.section = ClassSection.objects.create(department=self.dept, semester=5, section="A")
        
        # Student A
        self.user_a = User.objects.create_user(
            username="student_a", password="Password@123", role=UserRole.STUDENT, usn="1CS21CS001"
        )
        self.student_a = StudentProfile.objects.create(
            user=self.user_a, usn="1CS21CS001", full_name="Student Alpha",
            department=self.dept, class_section=self.section
        )

        # Student B
        self.user_b = User.objects.create_user(
            username="student_b", password="Password@123", role=UserRole.STUDENT, usn="1CS21CS002"
        )
        self.student_b = StudentProfile.objects.create(
            user=self.user_b, usn="1CS21CS002", full_name="Student Beta",
            department=self.dept, class_section=self.section
        )

        # Category & Tickets
        self.category = BenefitCategory.objects.create(
            name="Hackathon OD", code="HACK_SEC", department=self.dept,
            category_type=BenefitCategoryType.ON_DUTY
        )
        from django.utils import timezone
        self.ticket_b = BenefitTicket.objects.create(
            ticket_number="ATD-2026-90002",
            student=self.student_b,
            category=self.category,
            title="External Hackathon",
            description="Participant",
            start_date=datetime.date(2026, 11, 10),
            end_date=datetime.date(2026, 11, 12),
            calculated_deadline=timezone.now() + datetime.timedelta(days=5),
            status=TicketStatus.SUBMITTED
        )

        # Evidence Document for Ticket B
        dummy_file = SimpleUploadedFile("evidence_b.pdf", b"%PDF-1.4 test evidence", content_type="application/pdf")
        self.doc_b = TicketDocument.objects.create(
            ticket=self.ticket_b,
            document_type="CERTIFICATE",
            file=dummy_file,
            original_filename="evidence_b.pdf",
            uploaded_by=self.user_b
        )

        # Faculty Members
        self.user_lecturer = User.objects.create_user(
            username="prof_smith", password="Password@123", role=UserRole.LECTURER,
            faculty_id="FAC_CS01", department=self.dept
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.user_lecturer, faculty_id="FAC_CS01", full_name="Prof Smith",
            department=self.dept
        )

        self.user_hod = User.objects.create_user(
            username="hod_cs", password="Password@123", role=UserRole.HOD,
            faculty_id="HOD_CS01", department=self.dept
        )

        self.user_coord = User.objects.create_user(
            username="coord_fest", password="Password@123", role=UserRole.EVENT_COORDINATOR,
            faculty_id="COORD_01", department=self.dept
        )

    def test_student_cannot_access_another_student_ticket(self):
        """Student A cannot view Ticket B (IDOR prevention -> 403 Forbidden)."""
        client = Client()
        client.login(username="student_a", password="Password@123")
        response = client.get(reverse('benefits:ticket_detail', args=[self.ticket_b.id]))
        self.assertEqual(response.status_code, 403)

    def test_student_cannot_download_another_student_evidence(self):
        """Student A cannot download Ticket B's document (IDOR -> 403 Forbidden)."""
        client = Client()
        client.login(username="student_a", password="Password@123")
        response = client.get(reverse('benefits:ticket_document_download', args=[self.doc_b.id]))
        self.assertEqual(response.status_code, 403)

    def test_coordinator_cannot_access_medical_records(self):
        """Event Coordinator is strictly prohibited from accessing medical records (HIPAA/FERPA privacy)."""
        med_doc = MedicalDocument.objects.create(
            document_id="MED-2026-90001",
            ticket=self.ticket_b,
            student=self.student_b,
            original_file=SimpleUploadedFile("scan.jpg", b"fake image", content_type="image/jpeg"),
            original_filename="scan.jpg",
            uploaded_by=self.user_b
        )
        client = Client()
        client.login(username="coord_fest", password="Password@123")
        response = client.get(reverse('medical:side_by_side_review', args=[med_doc.document_id]))
        self.assertEqual(response.status_code, 403)

    def test_student_cannot_adjudicate_hod_decisions(self):
        """Students cannot submit HOD decision reviews (Privilege escalation -> 403)."""
        client = Client()
        client.login(username="student_a", password="Password@123")
        response = client.post(reverse('benefits:hod_ticket_review', args=[self.ticket_b.id]), {
            'action': 'APPROVE',
            'decision_reason': 'Self-approval exploit attempt'
        })
        self.assertEqual(response.status_code, 403)

    def test_lecturer_cannot_adjudicate_hod_decisions(self):
        """Lecturers cannot finalize HOD approval decisions -> 403 Forbidden."""
        client = Client()
        client.login(username="prof_smith", password="Password@123")
        response = client.post(reverse('benefits:hod_ticket_review', args=[self.ticket_b.id]), {
            'action': 'APPROVE',
            'decision_reason': 'Unauthorized lecturer approval'
        })
        self.assertEqual(response.status_code, 403)


class BusinessRulesAndCalculationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.dept = Department.objects.create(name="Electronics", code="ECE")
        self.section = ClassSection.objects.create(department=self.dept, semester=4, section="A")
        self.subject = Subject.objects.create(name="Signals & Systems", code="EC401", department=self.dept)
        
        self.user_s = User.objects.create_user(
            username="stu_ece", password="Password@123", role=UserRole.STUDENT, usn="1EC22EC010"
        )
        self.student = StudentProfile.objects.create(
            user=self.user_s, usn="1EC22EC010", full_name="ECE Student",
            department=self.dept, class_section=self.section
        )

        self.user_prof = User.objects.create_user(
            username="prof_ece", password="Password@123", role=UserRole.LECTURER, faculty_id="FAC_EC01"
        )
        self.prof = LecturerProfile.objects.create(
            user=self.user_prof, faculty_id="FAC_EC01", full_name="Prof ECE", department=self.dept
        )

        self.policy = AttendancePolicy.objects.create(
            department=self.dept,
            min_attendance_pct=Decimal('85.00'),
            od_calculation_rule=CalculationRule.COUNT_AS_PRESENT,
            medical_calculation_rule=CalculationRule.EXCLUDE_FROM_DENOMINATOR,
            healthy_threshold=Decimal('90.00'),
            warning_threshold=Decimal('75.00')
        )

    def test_od_benefit_prevents_double_counting(self):
        """
        When student is marked PRESENT physically and also has an OD adjustment,
        OD rule COUNT_AS_PRESENT must not count the class twice in the numerator!
        """
        session = ClassSession.objects.create(
            department=self.dept, subject=self.subject, class_section=self.section,
            lecturer=self.prof, date=datetime.date(2026, 11, 1), period_number=1,
            status=SessionStatus.CONDUCTED
        )
        AttendanceRecord.objects.create(
            session=session, student=self.student,
            physical_status=PhysicalAttendance.PRESENT,
            adjustment_status=AdjustmentStatus.APPROVED_OD
        )

        calc = AttendanceCalculatorService.calculate_subject_attendance(
            self.student, self.subject, self.policy
        )
        self.assertEqual(calc['total_conducted'], 1)
        self.assertEqual(calc['physical_present'], 1)
        self.assertEqual(calc['effective_present'], 1)  # Never 2!
        self.assertEqual(calc['effective_percentage'], 100.0)

    def test_medical_leave_excludes_from_denominator(self):
        """
        When policy is EXCLUDE_FROM_DENOMINATOR, an excused medical absence
        reduces the effective denominator.
        """
        # Session 1: Present
        s1 = ClassSession.objects.create(
            department=self.dept, subject=self.subject, class_section=self.section,
            lecturer=self.prof, date=datetime.date(2026, 11, 1), period_number=1,
            status=SessionStatus.CONDUCTED
        )
        AttendanceRecord.objects.create(
            session=s1, student=self.student,
            physical_status=PhysicalAttendance.PRESENT,
            adjustment_status=AdjustmentStatus.NONE
        )

        # Session 2: Excused Medical Leave (Hospitalization)
        s2 = ClassSession.objects.create(
            department=self.dept, subject=self.subject, class_section=self.section,
            lecturer=self.prof, date=datetime.date(2026, 11, 2), period_number=1,
            status=SessionStatus.CONDUCTED
        )
        AttendanceRecord.objects.create(
            session=s2, student=self.student,
            physical_status=PhysicalAttendance.ABSENT,
            adjustment_status=AdjustmentStatus.EXCUSED_MEDICAL
        )

        calc = AttendanceCalculatorService.calculate_subject_attendance(
            self.student, self.subject, self.policy
        )
        self.assertEqual(calc['total_conducted'], 2)
        self.assertEqual(calc['effective_conducted'], 1)  # 2 - 1 excused
        self.assertEqual(calc['effective_present'], 1)
        self.assertEqual(calc['effective_percentage'], 100.0)

    def test_login_rate_limiting_lockout(self):
        """5 failed login attempts trigger security lockout."""
        ip = "192.168.1.100"
        username = "brute_force_target"
        clear_failed_attempts(username, ip)

        for _ in range(4):
            record_failed_attempt(username, ip)
            limited, _ = is_rate_limited(username, ip)
            self.assertFalse(limited)

        # 5th failed attempt triggers lockout
        record_failed_attempt(username, ip)
        limited, remaining = is_rate_limited(username, ip)
        self.assertTrue(limited)
        self.assertGreater(remaining, 0)

        # Cleanup
        clear_failed_attempts(username, ip)

    def test_cryptographic_verification_token_entropy(self):
        """Verification tokens must be 32-hex characters with 128-bit entropy."""
        token1 = generate_verification_code()
        token2 = generate_verification_code()
        self.assertEqual(len(token1), 32)
        self.assertEqual(len(token2), 32)
        self.assertNotEqual(token1, token2)


class EndToEndIntegrationAndNavigationTests(TestCase):
    """
    Verifies full page connectivity, template URL resolution, reviewer task queues,
    analytics API JSON serialization, and role-based dashboard rendering.
    """

    def setUp(self):
        from django.utils import timezone
        from events.models import Event

        self.dept = Department.objects.create(name="Information Science", code="ISE")
        self.section = ClassSection.objects.create(department=self.dept, semester=5, section="A")
        self.subject = Subject.objects.create(name="Software Engineering", code="IS501", department=self.dept, semester=5)

        self.admin = User.objects.create_user(
            username="int_admin", password="Password@123", role=UserRole.ADMIN
        )
        self.hod = User.objects.create_user(
            username="int_hod", password="Password@123", role=UserRole.HOD,
            faculty_id="FAC_ISE_HOD", department=self.dept
        )
        self.lecturer_user = User.objects.create_user(
            username="int_lect", password="Password@123", role=UserRole.LECTURER,
            faculty_id="FAC_ISE_01", department=self.dept
        )
        self.lecturer = LecturerProfile.objects.create(
            user=self.lecturer_user, faculty_id="FAC_ISE_01", full_name="Prof. Integration", department=self.dept
        )
        SubjectAssignment.objects.create(
            lecturer=self.lecturer, subject=self.subject, class_section=self.section
        )
        self.coord = User.objects.create_user(
            username="int_coord", password="Password@123", role=UserRole.EVENT_COORDINATOR,
            faculty_id="COORD_ISE", department=self.dept
        )
        self.student_user = User.objects.create_user(
            username="int_stu", password="Password@123", role=UserRole.STUDENT,
            usn="1IS22IS001", department=self.dept
        )
        self.student = StudentProfile.objects.create(
            user=self.student_user, usn="1IS22IS001", full_name="Integration Student",
            department=self.dept, class_section=self.section, semester=5, section="A"
        )

        self.category = BenefitCategory.objects.create(
            name="Tech Symposium", code="SYMP_INT", department=self.dept,
            category_type=BenefitCategoryType.ON_DUTY
        )
        self.event = Event.objects.create(
            name="Annual Tech Fest", code="EVT-INT01", organizer="ISE Club", institution="College",
            start_date=datetime.date(2026, 11, 1), end_date=datetime.date(2026, 11, 2),
            created_by=self.coord
        )
        self.ticket_hod = BenefitTicket.objects.create(
            ticket_number="ATD-2026-88001",
            student=self.student,
            category=self.category,
            title="Symposium Attendance",
            description="Presented paper",
            start_date=datetime.date(2026, 11, 1),
            end_date=datetime.date(2026, 11, 2),
            calculated_deadline=timezone.now() + datetime.timedelta(days=5),
            status=TicketStatus.AWAITING_HOD_APPROVAL,
            assigned_lecturer=self.lecturer_user,
        )
        self.ticket_lect = BenefitTicket.objects.create(
            ticket_number="ATD-2026-88002",
            student=self.student,
            category=self.category,
            title="Medical Claim",
            description="Fever",
            start_date=datetime.date(2026, 11, 3),
            end_date=datetime.date(2026, 11, 4),
            calculated_deadline=timezone.now() + datetime.timedelta(days=5),
            status=TicketStatus.LECTURER_VERIFICATION,
            assigned_lecturer=self.lecturer_user,
        )
        self.med_doc = MedicalDocument.objects.create(
            document_id="MED-2026-88001",
            ticket=self.ticket_lect,
            student=self.student,
            original_file=SimpleUploadedFile("rx.jpg", b"fake-img", content_type="image/jpeg"),
            original_filename="rx.jpg",
            uploaded_by=self.student_user,
            human_verification_status=HumanVerificationStatus.UNREVIEWED,
        )

    def test_hod_ticket_list_and_detail_resolve_without_noreversematch(self):
        """HOD Benefit Approvals list & ticket detail render without NoReverseMatch."""
        c = Client()
        c.force_login(self.hod)
        r1 = c.get(reverse('benefits:hod_ticket_list'))
        self.assertEqual(r1.status_code, 200)
        self.assertContains(r1, self.ticket_hod.ticket_number)

        r2 = c.get(reverse('benefits:ticket_detail', args=[self.ticket_hod.id]))
        self.assertEqual(r2.status_code, 200)

    def test_lecturer_ticket_list_and_dashboard_with_pending_medical_doc(self):
        """Lecturer queue and dashboard render cleanly with pending tickets & medical OCR docs."""
        c = Client()
        c.force_login(self.lecturer_user)
        r1 = c.get(reverse('benefits:lecturer_ticket_list'))
        self.assertEqual(r1.status_code, 200)
        self.assertContains(r1, self.ticket_lect.ticket_number)

        r2 = c.get(reverse('core:lecturer_dashboard'))
        self.assertEqual(r2.status_code, 200)
        self.assertContains(r2, self.med_doc.document_id)

    def test_coordinator_dashboard_and_reviewer_tasks_hub(self):
        """Coordinator dashboard and Reviewer Tasks Hub render cleanly for Coordinator & Admin."""
        c = Client()
        c.force_login(self.coord)
        r_dash = c.get(reverse('core:coordinator_dashboard'))
        self.assertEqual(r_dash.status_code, 200)
        self.assertContains(r_dash, self.event.code)

        r_tasks = c.get(reverse('benefits:reviewer_tasks'))
        self.assertEqual(r_tasks.status_code, 200)

        c.force_login(self.admin)
        r_admin_tasks = c.get(reverse('benefits:reviewer_tasks'))
        self.assertEqual(r_admin_tasks.status_code, 200)

    def test_analytics_api_json_for_all_roles(self):
        """Analytics JSON API returns HTTP 200 valid JSON for every role."""
        c = Client()
        for user, scope in [
            (self.student_user, 'student'),
            (self.lecturer_user, 'lecturer'),
            (self.hod, 'hod'),
            (self.coord, 'coordinator'),
            (self.admin, 'admin'),
        ]:
            c.force_login(user)
            resp = c.get(reverse('reports:analytics_api'), {'scope': scope})
            self.assertEqual(resp.status_code, 200, f"Analytics API failed for {scope}")
            self.assertIsInstance(resp.json(), dict)


class UGCoordinatorAndHODEquivalenceTests(TestCase):
    """
    Verifies that UG Coordinator has full HOD-equivalent authority within their department
    while preserving distinct user identities, audit trails, and cross-department isolation.
    """

    def setUp(self):
        from django.utils import timezone
        from benefits.models import TicketTimeline

        self.dept_cse = Department.objects.create(name="Computer Science & Engineering", code="CSE")
        self.dept_ece = Department.objects.create(name="Electronics & Communication", code="ECE")

        self.sec_cse = ClassSection.objects.create(department=self.dept_cse, semester=5, section="A")
        self.sec_ece = ClassSection.objects.create(department=self.dept_ece, semester=5, section="A")

        self.hod_cse = User.objects.create_user(
            username="hod_cse_eq", password="TestPass@123", role=UserRole.HOD,
            faculty_id="FAC_HOD_EQ", full_name="Dr. HOD CSE", department=self.dept_cse
        )
        self.ug_coord_cse = User.objects.create_user(
            username="ug_coord_cse_eq", password="TestPass@123", role=UserRole.UG_COORDINATOR,
            faculty_id="FAC_UGC_EQ", full_name="Prof. UG Coordinator CSE", department=self.dept_cse
        )
        self.stu_cse_user = User.objects.create_user(
            username="1CS22CS099", password="TestPass@123", role=UserRole.STUDENT,
            usn="1CS22CS099", department=self.dept_cse
        )
        self.stu_cse = StudentProfile.objects.create(
            user=self.stu_cse_user, usn="1CS22CS099", full_name="CSE Student",
            department=self.dept_cse, class_section=self.sec_cse, semester=5, section="A"
        )
        self.stu_ece = StudentProfile.objects.create(
            usn="1EC22EC099", full_name="ECE Student",
            department=self.dept_ece, class_section=self.sec_ece, semester=5, section="A"
        )

        self.cat = BenefitCategory.objects.create(
            name="Conference OD", code="CONF_EQ", department=self.dept_cse,
            category_type=BenefitCategoryType.ON_DUTY
        )
        self.ticket_cse_1 = BenefitTicket.objects.create(
            ticket_number="ATD-2026-77001", student=self.stu_cse, category=self.cat,
            title="IEEE Conference", description="Paper presentation",
            start_date=datetime.date(2026, 11, 5), end_date=datetime.date(2026, 11, 6),
            calculated_deadline=timezone.now() + datetime.timedelta(days=5),
            status=TicketStatus.AWAITING_HOD_APPROVAL
        )
        self.ticket_cse_2 = BenefitTicket.objects.create(
            ticket_number="ATD-2026-77002", student=self.stu_cse, category=self.cat,
            title="Workshop", description="Cloud workshop",
            start_date=datetime.date(2026, 11, 7), end_date=datetime.date(2026, 11, 8),
            calculated_deadline=timezone.now() + datetime.timedelta(days=5),
            status=TicketStatus.AWAITING_HOD_APPROVAL
        )
        self.ticket_ece = BenefitTicket.objects.create(
            ticket_number="ATD-2026-77003", student=self.stu_ece, category=self.cat,
            title="ECE Expo", description="Hardware expo",
            start_date=datetime.date(2026, 11, 5), end_date=datetime.date(2026, 11, 6),
            calculated_deadline=timezone.now() + datetime.timedelta(days=5),
            status=TicketStatus.AWAITING_HOD_APPROVAL
        )

    def test_both_login_and_receive_identical_hod_dashboard_and_navigation(self):
        """Both HOD and UG Coordinator log in, land on HOD Command Center, and see identical HOD sidebar."""
        for uname in ("hod_cse_eq", "ug_coord_cse_eq"):
            c = Client()
            logged_in = c.login(username=uname, password="TestPass@123")
            self.assertTrue(logged_in, f"Login failed for {uname}")
            r_root = c.get(reverse('core:dashboard_router'))
            self.assertRedirects(r_root, reverse('core:hod_dashboard'))
            r_dash = c.get(reverse('core:hod_dashboard'))
            self.assertEqual(r_dash.status_code, 200)
            self.assertContains(r_dash, "HOD Command Center")
            self.assertContains(r_dash, "Attendance & Shortage Desk")
            self.assertContains(r_dash, "Benefit Approvals")
            self.assertContains(r_dash, "Reviewer Tasks Hub")
            self.assertContains(r_dash, "Attendance Policy")

    def test_ug_coordinator_accesses_all_hod_operational_pages(self):
        """UG Coordinator can access Shortage Desk, Student Edit, Benefit Approvals, Tasks Hub, Reports, Audit."""
        c = Client()
        c.force_login(self.ug_coord_cse)
        for url in [
            reverse('attendance:hod_dashboard'),
            reverse('academic:student_edit', args=[self.stu_cse.id]),
            reverse('benefits:hod_ticket_list'),
            reverse('benefits:reviewer_tasks'),
            reverse('attendance:attendance_policy'),
            reverse('reports:hub'),
        ]:
            resp = c.get(url)
            self.assertEqual(resp.status_code, 200, f"UG Coordinator failed to access {url}")

        # Student PDF download & Department Report export
        r_stu_pdf = c.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE', 'student_id': self.stu_cse.id, 'format': 'PDF'
        })
        self.assertEqual(r_stu_pdf.status_code, 200)
        self.assertEqual(r_stu_pdf['Content-Type'], 'application/pdf')

        r_dept_xlsx = c.get(reverse('reports:export'), {
            'report_type': 'DEPARTMENT_ATTENDANCE', 'format': 'EXCEL'
        })
        self.assertEqual(r_dept_xlsx.status_code, 200)

    def test_ug_coordinator_and_hod_final_approval_preserve_distinct_identities(self):
        """HOD and UG Coordinator can both adjudicate CSE tickets and retain separate identities in audit trail."""
        from benefits.models import TicketTimeline

        c_hod = Client()
        c_hod.force_login(self.hod_cse)
        r1 = c_hod.post(reverse('benefits:hod_ticket_review', args=[self.ticket_cse_1.id]), {
            'decision': 'APPROVED', 'reason': 'Approved by HOD'
        })
        self.assertEqual(r1.status_code, 302)
        self.ticket_cse_1.refresh_from_db()
        self.assertIn(self.ticket_cse_1.status, [TicketStatus.APPROVED, TicketStatus.ATTENDANCE_UPDATED])
        self.assertEqual(self.ticket_cse_1.hod_decision_by, self.hod_cse)

        c_ugc = Client()
        c_ugc.force_login(self.ug_coord_cse)
        r2 = c_ugc.post(reverse('benefits:hod_ticket_review', args=[self.ticket_cse_2.id]), {
            'decision': 'REJECTED', 'reason': 'Rejected by UG Coordinator'
        })
        self.assertEqual(r2.status_code, 302)
        self.ticket_cse_2.refresh_from_db()
        self.assertEqual(self.ticket_cse_2.status, TicketStatus.REJECTED)
        self.assertEqual(self.ticket_cse_2.hod_decision_by, self.ug_coord_cse)
        tl = TicketTimeline.objects.filter(ticket=self.ticket_cse_2).order_by('-created_at').first()
        self.assertEqual(tl.actor, self.ug_coord_cse)

    def test_ug_coordinator_cross_department_isolation_enforced(self):
        """UG Coordinator of CSE is denied (403) access to ECE student PDF, edit, and ECE ticket approval."""
        c = Client()
        c.force_login(self.ug_coord_cse)

        r_pdf = c.get(reverse('reports:export'), {
            'report_type': 'STUDENT_ATTENDANCE', 'student_id': self.stu_ece.id, 'format': 'PDF'
        })
        self.assertEqual(r_pdf.status_code, 403)

        r_edit = c.get(reverse('academic:student_edit', args=[self.stu_ece.id]))
        self.assertEqual(r_edit.status_code, 403)

        r_ticket = c.post(reverse('benefits:hod_ticket_review', args=[self.ticket_ece.id]), {
            'decision': 'APPROVE', 'reason': 'Cross-dept attempt'
        })
        self.assertEqual(r_ticket.status_code, 403)


