import datetime
from datetime import timedelta
from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError

from accounts.models import User, UserRole
from core.models import Department
from academic.models import ClassSection, StudentProfile, LecturerProfile, Subject, EnrollmentStatus
from attendance.models import (
    ClassSession, AttendanceRecord, AttendancePolicy,
    SessionStatus, PhysicalAttendance, AdjustmentStatus, CalculationRule
)
from benefits.models import (
    BenefitCategory, BenefitCategoryType, DeadlineRuleType,
    BenefitTicket, TicketStatus, TicketPriority,
    TicketDocument, TicketTimeline, AttendanceAdjustment
)
from benefits.services.ticket_service import (
    add_working_days,
    calculate_deadline,
    generate_ticket_number,
    create_benefit_ticket,
    transition_ticket_status,
    process_lecturer_review,
    process_hod_decision,
    apply_attendance_adjustment,
    submit_clarification_response,
    submit_ticket_appeal,
)
from attendance.services.calculator import AttendanceCalculatorService


class BenefitsModuleTestCase(TestCase):
    def setUp(self):
        # 1. Pilot Department
        self.dept = Department.objects.create(
            name="Computer Science & Engineering",
            code="CSE",
            is_active=True
        )
        self.other_dept = Department.objects.create(
            name="Mechanical Engineering",
            code="ME",
            is_active=True
        )

        # 2. Pilot Class Section
        self.section = ClassSection.objects.create(
            department=self.dept,
            semester=5,
            section="A",
            academic_year="2025-2026",
            is_active=True
        )

        # 3. Pilot Subjects
        self.subject_dbms = Subject.objects.create(
            code="CS501",
            name="Database Management Systems",
            department=self.dept,
            semester=5,
            credits=4,
            is_active=True
        )
        self.subject_cn = Subject.objects.create(
            code="CS502",
            name="Computer Networks",
            department=self.dept,
            semester=5,
            credits=4,
            is_active=True
        )

        # 4. Users & Profiles
        # HOD
        self.hod_user = User.objects.create_user(
            username="hod_cse",
            email="hod.cse@institution.edu",
            password="password123",
            role=UserRole.HOD,
            department=self.dept,
            first_name="Alan",
            last_name="Turing"
        )
        # Lecturer
        self.lec_user = User.objects.create_user(
            username="lec_shankar",
            email="shankar@institution.edu",
            password="password123",
            role=UserRole.LECTURER,
            department=self.dept,
            first_name="Ravi",
            last_name="Shankar"
        )
        self.lec_profile = LecturerProfile.objects.create(
            user=self.lec_user,
            faculty_id="FAC-CSE-001",
            full_name="Prof. Ravi Shankar",
            department=self.dept,
            designation="Associate Professor",
            is_active=True
        )
        # Student 1 (Aarav)
        self.stu1_user = User.objects.create_user(
            username="aarav_stu",
            email="aarav@institution.edu",
            password="password123",
            role=UserRole.STUDENT,
            department=self.dept,
            first_name="Aarav",
            last_name="Sharma"
        )
        self.stu1_profile = StudentProfile.objects.create(
            user=self.stu1_user,
            usn="1CS21CS001",
            full_name="Aarav Sharma",
            email="aarav@institution.edu",
            department=self.dept,
            semester=5,
            section="A",
            academic_year="2025-2026",
            enrollment_status=EnrollmentStatus.ENROLLED
        )
        # Student 2 (Bhavana)
        self.stu2_user = User.objects.create_user(
            username="bhavana_stu",
            email="bhavana@institution.edu",
            password="password123",
            role=UserRole.STUDENT,
            department=self.dept,
            first_name="Bhavana",
            last_name="Gowda"
        )
        self.stu2_profile = StudentProfile.objects.create(
            user=self.stu2_user,
            usn="1CS21CS002",
            full_name="Bhavana Gowda",
            email="bhavana@institution.edu",
            department=self.dept,
            semester=5,
            section="A",
            academic_year="2025-2026",
            enrollment_status=EnrollmentStatus.ENROLLED
        )

        # 5. Attendance Policy
        self.policy = AttendancePolicy.objects.create(
            department=self.dept,
            min_attendance_pct=Decimal("85.00"),
            od_calculation_rule=CalculationRule.COUNT_AS_PRESENT,
            is_active=True
        )

        # 6. Benefit Categories
        self.cat_hackathon = BenefitCategory.objects.create(
            name="Hackathon",
            code="HACKATHON",
            category_type=BenefitCategoryType.ON_DUTY,
            standard_deadline_days=5,
            deadline_rule=DeadlineRuleType.POST_EVENT,
            requires_lecturer_verification=True,
            requires_document_upload=True,
            allow_late_submission_with_exception=True,
            is_active=True
        )
        self.cat_medical = BenefitCategory.objects.create(
            name="Medical Leave",
            code="MED_LEAVE",
            category_type=BenefitCategoryType.MEDICAL,
            standard_deadline_days=5,
            deadline_rule=DeadlineRuleType.POST_RETURN,
            requires_lecturer_verification=True,
            requires_document_upload=True,
            allow_late_submission_with_exception=True,
            is_active=True
        )
        self.cat_hospital = BenefitCategory.objects.create(
            name="Emergency Hospitalization",
            code="HOSPITALIZATION",
            category_type=BenefitCategoryType.HOSPITALIZATION,
            standard_deadline_days=10,
            deadline_rule=DeadlineRuleType.FLEXIBLE_EXCEPTION,
            requires_lecturer_verification=False,
            requires_document_upload=True,
            allow_late_submission_with_exception=True,
            is_active=True
        )

    # ---------------------------------------------------------
    # 1. Ticket Generation & Uniqueness Tests
    # ---------------------------------------------------------
    def test_ticket_number_generation_format_and_sequence(self):
        t1 = generate_ticket_number()
        year = timezone.now().year
        self.assertTrue(t1.startswith(f"ATD-{year}-"))
        self.assertEqual(len(t1), 14)  # ATD-2026-00001 = 14 chars

        # Create ticket with this number
        BenefitTicket.objects.create(
            ticket_number=t1,
            student=self.stu1_profile,
            category=self.cat_hackathon,
            title="Test Event 1",
            description="Details",
            start_date=timezone.now().date(),
            end_date=timezone.now().date(),
            calculated_deadline=timezone.now() + timedelta(days=5),
            declaration_confirmed=True
        )

        t2 = generate_ticket_number()
        self.assertNotEqual(t1, t2)
        # Should increment sequence
        seq1 = int(t1.split('-')[-1])
        seq2 = int(t2.split('-')[-1])
        self.assertEqual(seq2, seq1 + 1)

    # ---------------------------------------------------------
    # 2. Working Day & Deadline Calculation Tests
    # ---------------------------------------------------------
    def test_working_days_calculation_skips_weekends(self):
        # A Friday: 2026-10-02
        friday = datetime.date(2026, 10, 2)
        # Adding 1 working day should roll over to Monday 2026-10-05
        next_day = add_working_days(friday, 1)
        self.assertEqual(next_day, datetime.date(2026, 10, 5))
        self.assertEqual(next_day.weekday(), 0)  # Monday

        # Adding 5 working days from Monday: Monday -> Mon (5 working days later)
        monday = datetime.date(2026, 10, 5)
        after_5 = add_working_days(monday, 5)
        self.assertEqual(after_5, datetime.date(2026, 10, 12))

    def test_calculate_deadline_per_category_rule(self):
        start = timezone.now().date()
        end = start + timedelta(days=2)
        deadline = calculate_deadline(self.cat_hackathon, start, end)
        self.assertGreater(deadline.date(), end)
        self.assertEqual(deadline.hour, 23)
        self.assertEqual(deadline.minute, 59)

    # ---------------------------------------------------------
    # 3. Application Submission & Validation Tests
    # ---------------------------------------------------------
    def test_submission_requires_declaration(self):
        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")
        with self.assertRaises(ValidationError) as ctx:
            create_benefit_ticket(
                student=self.stu1_profile,
                category=self.cat_hackathon,
                title="Hackathon 2026",
                description="Coding competition",
                start_date=timezone.now().date(),
                end_date=timezone.now().date(),
                declaration_confirmed=False,
                uploaded_file=dummy_file,
                actor=self.stu1_user
            )
        self.assertIn("accuracy declaration", str(ctx.exception))

    def test_submission_invalid_date_range(self):
        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")
        with self.assertRaises(ValidationError) as ctx:
            create_benefit_ticket(
                student=self.stu1_profile,
                category=self.cat_hackathon,
                title="Hackathon 2026",
                description="Coding competition",
                start_date=timezone.now().date() + timedelta(days=5),
                end_date=timezone.now().date(),  # End earlier than start
                declaration_confirmed=True,
                uploaded_file=dummy_file,
                actor=self.stu1_user
            )
        self.assertIn("End date cannot be earlier", str(ctx.exception))

    def test_late_submission_requires_explanation_and_routes_to_exception(self):
        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")
        past_start = timezone.now().date() - timedelta(days=30)
        past_end = timezone.now().date() - timedelta(days=28)

        # Without explanation: must fail
        with self.assertRaises(ValidationError) as ctx:
            create_benefit_ticket(
                student=self.stu1_profile,
                category=self.cat_hackathon,
                title="Old Hackathon",
                description="Past event",
                start_date=past_start,
                end_date=past_end,
                declaration_confirmed=True,
                uploaded_file=dummy_file,
                late_submission_reason="",
                actor=self.stu1_user
            )
        self.assertIn("explanatory reason is mandatory", str(ctx.exception))

        # With explanation: routes to EXCEPTION_REVIEW
        ticket = create_benefit_ticket(
            student=self.stu1_profile,
            category=self.cat_hackathon,
            title="Old Hackathon with Reason",
            description="Past event",
            start_date=past_start,
            end_date=past_end,
            declaration_confirmed=True,
            uploaded_file=dummy_file,
            late_submission_reason="Had medical complications right after event.",
            actor=self.stu1_user
        )
        self.assertTrue(ticket.is_late_submission)
        self.assertTrue(ticket.exception_requested)
        self.assertEqual(ticket.status, TicketStatus.EXCEPTION_REVIEW)

    # ---------------------------------------------------------
    # 4. State Machine Transition Tests
    # ---------------------------------------------------------
    def test_state_machine_prevents_illegal_transitions(self):
        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")
        ticket = create_benefit_ticket(
            student=self.stu1_profile,
            category=self.cat_hackathon,
            title="Hackathon 2026",
            description="Coding competition",
            start_date=timezone.now().date(),
            end_date=timezone.now().date(),
            declaration_confirmed=True,
            uploaded_file=dummy_file,
            actor=self.stu1_user
        )
        self.assertEqual(ticket.status, TicketStatus.LECTURER_VERIFICATION)

        # Cannot jump directly from LECTURER_VERIFICATION to ATTENDANCE_UPDATED without HOD approval
        with self.assertRaises(ValidationError) as ctx:
            transition_ticket_status(ticket, TicketStatus.ATTENDANCE_UPDATED, actor=self.stu1_user)
        self.assertIn("Illegal state transition", str(ctx.exception))

    # ---------------------------------------------------------
    # 5. Lecturer Verification & Review Workflow
    # ---------------------------------------------------------
    def test_lecturer_review_workflow(self):
        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")
        ticket = create_benefit_ticket(
            student=self.stu1_profile,
            category=self.cat_hackathon,
            title="Hackathon 2026",
            description="Coding competition",
            start_date=timezone.now().date(),
            end_date=timezone.now().date(),
            declaration_confirmed=True,
            uploaded_file=dummy_file,
            actor=self.stu1_user
        )
        self.assertEqual(ticket.status, TicketStatus.LECTURER_VERIFICATION)

        # Lecturer recommends approval
        ticket = process_lecturer_review(
            ticket=ticket,
            lecturer=self.lec_user,
            recommendation='RECOMMENDED',
            comments="Attendance and participation verified in person."
        )
        self.assertEqual(ticket.status, TicketStatus.AWAITING_HOD_APPROVAL)
        self.assertEqual(ticket.lecturer_recommendation, 'RECOMMENDED')
        self.assertEqual(ticket.lecturer_reviewer, self.lec_user)

        # Check append-only timeline
        last_event = ticket.timeline_entries.last()
        self.assertEqual(last_event.actor, self.lec_user)
        self.assertIn("RECOMMENDED", last_event.action)

    # ---------------------------------------------------------
    # 6. Clarification Workflow & Document Versioning
    # ---------------------------------------------------------
    def test_clarification_workflow_preserves_versioning(self):
        dummy_file1 = SimpleUploadedFile("cert_v1.pdf", b"version 1 proof", content_type="application/pdf")
        ticket = create_benefit_ticket(
            student=self.stu1_profile,
            category=self.cat_hackathon,
            title="Hackathon 2026",
            description="Coding competition",
            start_date=timezone.now().date(),
            end_date=timezone.now().date(),
            declaration_confirmed=True,
            uploaded_file=dummy_file1,
            actor=self.stu1_user
        )
        self.assertEqual(ticket.documents.count(), 1)
        self.assertEqual(ticket.documents.first().version, 1)

        # Lecturer requests clarification
        ticket = process_lecturer_review(
            ticket=ticket,
            lecturer=self.lec_user,
            recommendation='NEEDS_INFO',
            comments="Please upload the certificate signed by the principal."
        )
        self.assertEqual(ticket.status, TicketStatus.NEED_CLARIFICATION)

        # Student submits clarification response with new v2 document
        dummy_file2 = SimpleUploadedFile("cert_v2_signed.pdf", b"version 2 proof signed", content_type="application/pdf")
        ticket = submit_clarification_response(
            ticket=ticket,
            student_user=self.stu1_user,
            response_notes="Attached the signed certificate as requested.",
            uploaded_file=dummy_file2
        )
        # Should now have 2 documents
        self.assertEqual(ticket.documents.count(), 2)
        v2_doc = ticket.documents.order_by('-version').first()
        self.assertEqual(v2_doc.version, 2)
        self.assertIn("cert_v2_signed", v2_doc.original_filename)

        # Original v1 document still exists!
        v1_doc = ticket.documents.order_by('version').first()
        self.assertEqual(v1_doc.version, 1)
        self.assertIn("cert_v1", v1_doc.original_filename)

    # ---------------------------------------------------------
    # 7. HOD Approval & Automatic Attendance Adjustment
    # ---------------------------------------------------------
    def test_hod_approval_creates_attendance_adjustment_non_destructively(self):
        # Create 3 conducted sessions for student's class
        s_date = timezone.now().date()
        sess1 = ClassSession.objects.create(
            department=self.dept,
            subject=self.subject_dbms,
            class_section=self.section,
            semester=5,
            section="A",
            lecturer=self.lec_profile,
            date=s_date,
            period_number=1,
            status=SessionStatus.CONDUCTED
        )
        sess2 = ClassSession.objects.create(
            department=self.dept,
            subject=self.subject_cn,
            class_section=self.section,
            semester=5,
            section="A",
            lecturer=self.lec_profile,
            date=s_date,
            period_number=2,
            status=SessionStatus.CONDUCTED
        )

        # Aarav was marked ABSENT physically
        rec1 = AttendanceRecord.objects.create(
            session=sess1,
            student=self.stu1_profile,
            physical_status=PhysicalAttendance.ABSENT,
            adjustment_status=AdjustmentStatus.NONE
        )
        rec2 = AttendanceRecord.objects.create(
            session=sess2,
            student=self.stu1_profile,
            physical_status=PhysicalAttendance.ABSENT,
            adjustment_status=AdjustmentStatus.NONE
        )

        # Create ticket for Aarav on this date
        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")
        ticket = create_benefit_ticket(
            student=self.stu1_profile,
            category=self.cat_hackathon,
            title="SIH Hackathon 2026",
            description="National Hackathon Finals",
            start_date=s_date,
            end_date=s_date,
            declaration_confirmed=True,
            uploaded_file=dummy_file,
            actor=self.stu1_user
        )

        # Lecturer recommends approval
        ticket = process_lecturer_review(ticket, self.lec_user, 'RECOMMENDED', "Approved team participation.")

        # HOD approves ticket
        ticket = process_hod_decision(
            ticket=ticket,
            hod=self.hod_user,
            decision='APPROVED',
            reason="Official college representation approved with On-Duty attendance credit."
        )

        # Status must be ATTENDANCE_UPDATED
        self.assertEqual(ticket.status, TicketStatus.ATTENDANCE_UPDATED)

        # Verify AttendanceAdjustment record created
        adj = AttendanceAdjustment.objects.filter(ticket=ticket).first()
        self.assertIsNotNone(adj)
        self.assertEqual(adj.student, self.stu1_profile)
        self.assertEqual(adj.adjustment_type, 'APPROVED_OD')
        self.assertEqual(adj.affected_sessions_count, 2)

        # Refresh attendance records
        rec1.refresh_from_db()
        rec2.refresh_from_db()

        # Physical status MUST remain ABSENT (never overwritten!)
        self.assertEqual(rec1.physical_status, PhysicalAttendance.ABSENT)
        self.assertEqual(rec2.physical_status, PhysicalAttendance.ABSENT)

        # Adjustment status MUST be APPROVED_OD
        self.assertEqual(rec1.adjustment_status, AdjustmentStatus.APPROVED_OD)
        self.assertEqual(rec2.adjustment_status, AdjustmentStatus.APPROVED_OD)

        # Check that Central Calculator counts APPROVED_OD as present under policy
        stats = AttendanceCalculatorService.calculate_overall_attendance(self.stu1_profile)
        self.assertEqual(stats['total_conducted'], 2)
        self.assertEqual(stats['physical_present'], 0)  # physically present = 0
        self.assertEqual(stats['approved_od'], 2)    # OD = 2
        # Under COUNT_AS_PRESENT rule, percentage should be (0 + 2) / 2 = 100.0%
        self.assertEqual(stats['effective_percentage'], 100.0)

    # ---------------------------------------------------------
    # 8. Student Isolation & RBAC Security Tests
    # ---------------------------------------------------------
    def test_student_isolation_cannot_view_or_appeal_others_ticket(self):
        client = Client()
        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")
        ticket = create_benefit_ticket(
            student=self.stu1_profile,
            category=self.cat_hackathon,
            title="Aarav's Hackathon",
            description="Hackathon",
            start_date=timezone.now().date(),
            end_date=timezone.now().date(),
            declaration_confirmed=True,
            uploaded_file=dummy_file,
            actor=self.stu1_user
        )

        # Login as Bhavana (Student 2)
        client.login(username="bhavana_stu", password="password123")

        # Try to view Aarav's ticket
        url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})
        response = client.get(url)
        # Must be 403 Forbidden
        self.assertEqual(response.status_code, 403)

        # Try to submit clarification on Aarav's ticket
        clarif_url = reverse('benefits:ticket_clarification_submit', kwargs={'ticket_id': ticket.id})
        resp_post = client.post(clarif_url, {'clarification_notes': 'Malicious clarification'})
        self.assertEqual(resp_post.status_code, 403)

    # ---------------------------------------------------------
    # 9. Appeal Workflow Tests
    # ---------------------------------------------------------
    def test_appeal_rejected_ticket_workflow(self):
        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")
        ticket = create_benefit_ticket(
            student=self.stu1_profile,
            category=self.cat_hackathon,
            title="Rejected Event",
            description="Event",
            start_date=timezone.now().date(),
            end_date=timezone.now().date(),
            declaration_confirmed=True,
            uploaded_file=dummy_file,
            actor=self.stu1_user
        )
        ticket = process_lecturer_review(ticket, self.lec_user, 'NOT_RECOMMENDED', "Discrepancy noted.")
        ticket = process_hod_decision(ticket, self.hod_user, 'REJECTED', "Insufficient justification.")
        self.assertEqual(ticket.status, TicketStatus.REJECTED)

        # Student submits appeal
        dummy_appeal_file = SimpleUploadedFile("appeal.pdf", b"appeal proof", content_type="application/pdf")
        ticket = submit_ticket_appeal(
            ticket=ticket,
            student_user=self.stu1_user,
            appeal_reason="Event was officially sponsored by institution contrary to initial review note.",
            uploaded_file=dummy_appeal_file
        )
        self.assertEqual(ticket.status, TicketStatus.APPEALED)
        self.assertTrue(ticket.is_appealed)

        # Cannot appeal a second time
        with self.assertRaises(ValidationError) as ctx:
            submit_ticket_appeal(ticket, self.stu1_user, "Second appeal")
        self.assertIn("Only rejected tickets can be appealed", str(ctx.exception))
