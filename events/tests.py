import io
import datetime
from datetime import timedelta
import openpyxl
import pymupdf as fitz
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError

from accounts.models import User, UserRole
from core.models import Department
from academic.models import StudentProfile, EnrollmentStatus
from benefits.models import BenefitCategory, BenefitCategoryType, BenefitTicket, TicketStatus
from benefits.services.ticket_service import create_benefit_ticket
from events.models import (
    Event, EventType, EventStatus, EventApprovalStatus,
    EventImportBatch, EventParticipant, ImportFileType,
    ImportProcessingStatus, MatchingStatus, VerificationStatus
)
from events.parsers import (
    parse_pdf_participants,
    parse_excel_participants,
    parse_csv_participants
)
from events.services import (
    match_student_row,
    process_and_create_import_batch,
    commit_import_batch,
    certify_event_batch,
)


class EventImportAndVerificationTestCase(TestCase):
    def setUp(self):
        # 1. Department
        self.dept = Department.objects.create(
            name="Computer Science & Engineering",
            code="CSE",
            is_active=True
        )

        # 2. Users
        self.admin_user = User.objects.create_user(
            username="admin_user",
            email="admin@college.edu",
            password="password123",
            role=UserRole.ADMIN,
            is_staff=True,
            is_superuser=True
        )
        self.hod_user = User.objects.create_user(
            username="hod_user",
            email="hod@college.edu",
            password="password123",
            role=UserRole.HOD,
            department=self.dept
        )
        self.coord_user = User.objects.create_user(
            username="coord_user",
            email="coord@college.edu",
            password="password123",
            role=UserRole.EVENT_COORDINATOR,
            department=self.dept,
            first_name="Anita",
            last_name="Sharma"
        )
        self.student1_user = User.objects.create_user(
            username="student1",
            email="student1@college.edu",
            password="password123",
            role=UserRole.STUDENT,
            department=self.dept
        )
        self.student2_user = User.objects.create_user(
            username="student2",
            email="student2@college.edu",
            password="password123",
            role=UserRole.STUDENT,
            department=self.dept
        )

        # 3. Student Profiles
        self.stu1 = StudentProfile.objects.create(
            user=self.student1_user,
            usn="1CS21CS001",
            full_name="Aarav Sharma",
            email="student1@college.edu",
            department=self.dept,
            semester=5,
            section="A",
            enrollment_status=EnrollmentStatus.ENROLLED
        )
        self.stu2 = StudentProfile.objects.create(
            user=self.student2_user,
            usn="1CS21CS002",
            full_name="Bhavana Gowda",
            email="student2@college.edu",
            department=self.dept,
            semester=5,
            section="A",
            enrollment_status=EnrollmentStatus.ENROLLED
        )

        # 4. Benefit Category & Event
        self.cat_hackathon = BenefitCategory.objects.create(
            name="Hackathon & Competitions",
            code="HACKATHON",
            category_type=BenefitCategoryType.ON_DUTY,
            standard_deadline_days=5,
            is_active=True
        )
        self.event = Event.objects.create(
            code="EVT-2026-SIH01",
            name="Smart India Hackathon 2026",
            event_type=EventType.HACKATHON,
            category=self.cat_hackathon,
            organizer="AICTE Innovation Cell",
            institution="VTU Regional Center",
            start_date=timezone.now().date(),
            end_date=timezone.now().date() + timedelta(days=2),
            location="Bengaluru Nodal Center",
            description="National Hackathon Finals",
            event_status=EventStatus.ONGOING,
            approval_status=EventApprovalStatus.APPROVED,
            created_by=self.coord_user
        )
        self.event.eligible_departments.add(self.dept)

    # ---------------------------------------------------------
    # 1. PDF Parser & Scanned PDF Detection Tests
    # ---------------------------------------------------------
    def test_pdf_extraction_digital_text(self):
        # Create in-memory digital PDF with PyMuPDF
        doc = fitz.open()
        page = doc.new_page()
        text = (
            "Smart India Hackathon 2026 Participant List\n"
            "USN\tStudent Name\tRole\n"
            "1CS21CS001\tAarav Sharma\tFinalist\n"
            "1CS21CS002\tBhavana Gowda\tTeam Lead\n"
        )
        page.insert_text((50, 72), text)
        pdf_bytes = doc.tobytes()
        doc.close()

        rows, diag = parse_pdf_participants(pdf_bytes)
        self.assertFalse(diag['is_scanned_pdf'])
        self.assertEqual(len(rows), 2)
        usns = [r['usn'] for r in rows]
        self.assertIn("1CS21CS001", usns)
        self.assertIn("1CS21CS002", usns)

    def test_pdf_extraction_scanned_pdf_detection(self):
        # Create empty PDF with no text layer (simulating scanned image document)
        doc = fitz.open()
        doc.new_page()
        pdf_bytes = doc.tobytes()
        doc.close()

        rows, diag = parse_pdf_participants(pdf_bytes)
        self.assertTrue(diag['is_scanned_pdf'])
        self.assertIn("scanned document", diag['message'])

    # ---------------------------------------------------------
    # 2. Excel & CSV Extraction & Security Tests
    # ---------------------------------------------------------
    def test_excel_extraction_and_formula_injection_defense(self):
        # Create in-memory workbook with formula injection attempt
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Participants"
        ws.append(["USN", "Student Name", "Role"])
        # Dangerous formula string: =cmd|' /C calc'!A0
        ws.append(["1CS21CS001", "=cmd|' /C calc'!A0", "Member"])
        ws.append(["1CS21CS002", "+Bhavana Gowda", "Team Lead"])

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)

        rows, diag = parse_excel_participants(buf.getvalue())
        self.assertEqual(len(rows), 2)
        # Verify formula trigger '=' was stripped!
        self.assertFalse(rows[0]['name'].startswith('='))
        # Verify leading '+' was stripped!
        self.assertFalse(rows[1]['name'].startswith('+'))
        self.assertEqual(rows[1]['name'], "Bhavana Gowda")

    def test_csv_extraction_with_headers(self):
        csv_content = (
            "USN,Student Name,Role\n"
            "1CS21CS001,Aarav Sharma,Participant\n"
            "1CS21CS002,Bhavana Gowda,Leader\n"
        )
        rows, diag = parse_csv_participants(csv_content.encode('utf-8'))
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]['usn'], "1CS21CS001")
        self.assertEqual(rows[0]['name'], "Aarav Sharma")

    # ---------------------------------------------------------
    # 3. Matching Engine & Discrepancy Rules
    # ---------------------------------------------------------
    def test_matching_rules(self):
        seen = set()

        # 1. Exact Match
        status1, stu1, diag1 = match_student_row({'usn': '1CS21CS001', 'name': 'Aarav Sharma'}, seen)
        self.assertEqual(status1, MatchingStatus.EXACT_MATCH)
        self.assertEqual(stu1, self.stu1)

        # 2. Duplicate Entry
        status_dup, _, _ = match_student_row({'usn': '1CS21CS001', 'name': 'Aarav Sharma'}, seen)
        self.assertEqual(status_dup, MatchingStatus.DUPLICATE_ENTRY)

        # 3. Name Mismatch (USN exists, but name in file is completely different)
        status2, stu2, diag2 = match_student_row({'usn': '1CS21CS002', 'name': 'Rohan Gupta'}, seen)
        self.assertEqual(status2, MatchingStatus.NAME_MISMATCH)
        self.assertEqual(stu2, self.stu2)
        self.assertIn("Name mismatch", diag2['warning'])

        # 4. Student Not Found
        status3, stu3, diag3 = match_student_row({'usn': '1CS21CS099', 'name': 'Unknown Person'}, seen)
        self.assertEqual(status3, MatchingStatus.STUDENT_NOT_FOUND)
        self.assertIsNone(stu3)

        # 5. Invalid USN format
        status4, _, _ = match_student_row({'usn': 'INVALID_USN', 'name': 'Test'}, seen)
        self.assertEqual(status4, MatchingStatus.INVALID_USN)

        # 6. Missing USN
        status5, _, _ = match_student_row({'usn': '', 'name': 'No USN'}, seen)
        self.assertEqual(status5, MatchingStatus.MISSING_USN)

    # ---------------------------------------------------------
    # 4. Import Batch Processing, Preview & Commit
    # ---------------------------------------------------------
    def test_import_batch_workflow_and_preview(self):
        # Create Excel file
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["USN", "Student Name", "Role"])
        ws.append(["1CS21CS001", "Aarav Sharma", "Member"])
        ws.append(["1CS21CS002", "Bhavana G", "Lead"])   # Name compatible
        ws.append(["1CS21CS099", "External Student", "Guest"]) # Not in DB

        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        uploaded = SimpleUploadedFile("roster.xlsx", buf.getvalue(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")

        # Process and construct preview
        batch = process_and_create_import_batch(
            event=self.event,
            uploaded_file=uploaded,
            uploaded_by=self.coord_user
        )
        self.assertEqual(batch.processing_status, ImportProcessingStatus.PARSED)
        self.assertEqual(batch.total_rows, 3)
        self.assertEqual(batch.matched_count, 2)
        self.assertEqual(batch.not_found_count, 1)

        # Commit batch
        created = commit_import_batch(batch, committing_user=self.coord_user)
        self.assertEqual(created, 3)
        self.assertEqual(batch.processing_status, ImportProcessingStatus.COMMITTED)

        # Verify EventParticipant records created
        p1 = EventParticipant.objects.get(event=self.event, usn="1CS21CS001")
        self.assertEqual(p1.student, self.stu1)
        self.assertEqual(p1.verification_status, VerificationStatus.VERIFIED)

        # Duplicate commit should raise ValidationError
        with self.assertRaises(ValidationError):
            commit_import_batch(batch, committing_user=self.coord_user)

    # ---------------------------------------------------------
    # 5. Coordinator Batch Certification
    # ---------------------------------------------------------
    def test_coordinator_batch_certification(self):
        batch = EventImportBatch.objects.create(
            batch_id="EIB-2026-00099",
            event=self.event,
            file_name="roster.xlsx",
            file_hash="dummyhash",
            file_type=ImportFileType.EXCEL,
            uploaded_by=self.coord_user,
            processing_status=ImportProcessingStatus.COMMITTED
        )
        p = EventParticipant.objects.create(
            event=self.event,
            student=self.stu1,
            usn="1CS21CS001",
            student_name_in_source="Aarav Sharma",
            source_batch=batch,
            verification_status=VerificationStatus.PENDING_VERIFICATION
        )

        certify_event_batch(batch, certifying_user=self.coord_user, notes="Official gate registry certified.")
        batch.refresh_from_db()
        p.refresh_from_db()

        self.assertTrue(batch.is_certified)
        self.assertEqual(batch.certified_by, self.coord_user)
        self.assertEqual(p.verification_status, VerificationStatus.VERIFIED)

    # ---------------------------------------------------------
    # 6. Event Benefit Integration
    # ---------------------------------------------------------
    def test_benefit_ticket_auto_links_verified_participant(self):
        # Create verified participant
        EventParticipant.objects.create(
            event=self.event,
            student=self.stu1,
            usn="1CS21CS001",
            student_name_in_source="Aarav Sharma",
            verification_status=VerificationStatus.VERIFIED,
            verified_by=self.coord_user,
            verified_at=timezone.now()
        )

        dummy_file = SimpleUploadedFile("cert.pdf", b"pdf content", content_type="application/pdf")

        # Student applies for benefit selecting this event
        ticket = create_benefit_ticket(
            student=self.stu1,
            category=self.cat_hackathon,
            title="Smart India Hackathon",
            description="Hackathon finals",
            start_date=self.event.start_date,
            end_date=self.event.end_date,
            declaration_confirmed=True,
            uploaded_file=dummy_file,
            linked_event=self.event,
            actor=self.student1_user
        )

        self.assertEqual(ticket.linked_event, self.event)
        self.assertIsNotNone(ticket.linked_participant)
        self.assertTrue(ticket.is_coordinator_verified)
        self.assertEqual(ticket.coordinator_verified_by, self.coord_user)

    # ---------------------------------------------------------
    # 7. Role Permissions & File Security
    # ---------------------------------------------------------
    def test_student_cannot_create_event_or_import_roster(self):
        client = Client()
        client.login(username="student1", password="password123")

        # Student cannot access event creation
        resp_create = client.get(reverse('events:event_create'))
        self.assertEqual(resp_create.status_code, 403)

        # Student cannot access upload
        resp_upload = client.get(reverse('events:event_import_upload', kwargs={'event_id': self.event.id}))
        self.assertEqual(resp_upload.status_code, 403)
