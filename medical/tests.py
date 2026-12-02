import io
import datetime
from django.test import TestCase, Client
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.exceptions import ValidationError
from django.utils import timezone
import pymupdf as fitz

from accounts.models import User, UserRole
from core.models import Department
from academic.models import ClassSection, StudentProfile, LecturerProfile
from benefits.models import BenefitCategory, BenefitCategoryType, BenefitTicket, TicketStatus
from medical.models import (
    MedicalDocument,
    MedicalDocumentType,
    OCRProcessingStatus,
    HumanVerificationStatus,
    MedicalAccessAction,
    MedicalAccessLog,
    validate_medical_file_size,
)
from medical.ocr.mock_provider import MockHandwritingOCRProvider
from medical.ocr.factory import get_ocr_provider
from medical.services.document_service import (
    generate_medical_document_id,
    compute_file_hash,
    create_medical_document,
    run_ocr_for_document,
    save_reviewer_corrections,
    verify_medical_document,
)
from medical.services.pdf_generator import generate_medical_transcription_pdf


def make_dummy_pdf(text="Sample Clinical Document"):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 72), text, fontsize=12)
    b = doc.tobytes()
    doc.close()
    return b


class MedicalPhase6Tests(TestCase):
    def setUp(self):
        self.dept_cse = Department.objects.create(code="CSE", name="Computer Science")
        self.dept_ece = Department.objects.create(code="ECE", name="Electronics")

        self.cohort_cse = ClassSection.objects.create(
            department=self.dept_cse,
            semester=5,
            section="A",
            academic_year="2025-2026"
        )
        self.cohort_ece = ClassSection.objects.create(
            department=self.dept_ece,
            semester=5,
            section="A",
            academic_year="2025-2026"
        )

        # Users
        self.u_student1 = User.objects.create_user(
            username="student1", password="TestPass@123", role=UserRole.STUDENT, usn="1CS21CS001", department=self.dept_cse
        )
        self.student1 = StudentProfile.objects.create(
            user=self.u_student1,
            usn="1CS21CS001",
            full_name="Aarav Sharma",
            department=self.dept_cse,
            class_section=self.cohort_cse
        )

        self.u_student2 = User.objects.create_user(
            username="student2", password="TestPass@123", role=UserRole.STUDENT, usn="1CS21CS002", department=self.dept_cse
        )
        self.student2 = StudentProfile.objects.create(
            user=self.u_student2,
            usn="1CS21CS002",
            full_name="Bhavana Rao",
            department=self.dept_cse,
            class_section=self.cohort_cse
        )

        self.u_lec_cse = User.objects.create_user(
            username="lec_cse", password="TestPass@123", role=UserRole.LECTURER, faculty_id="FAC-CSE-01", department=self.dept_cse
        )
        self.lec_profile = LecturerProfile.objects.create(user=self.u_lec_cse, faculty_id="FAC-CSE-01", department=self.dept_cse)

        self.u_lec_ece = User.objects.create_user(
            username="lec_ece", password="TestPass@123", role=UserRole.LECTURER, faculty_id="FAC-ECE-01", department=self.dept_ece
        )

        self.u_hod_cse = User.objects.create_user(
            username="hod_cse", password="TestPass@123", role=UserRole.HOD, faculty_id="HOD-CSE-01", department=self.dept_cse
        )

        self.u_coord = User.objects.create_user(
            username="coord_user", password="TestPass@123", role=UserRole.EVENT_COORDINATOR, faculty_id="EVT-01", department=self.dept_cse
        )

        self.u_admin = User.objects.create_user(
            username="sysadmin", password="TestPass@123", role=UserRole.ADMIN, is_superuser=True
        )

        # Category and Ticket
        self.cat_med = BenefitCategory.objects.create(
            name="Medical Absence",
            code="MED_LEAVE_TEST",
            category_type=BenefitCategoryType.MEDICAL,
            requires_document_upload=True
        )

        today = timezone.now().date()
        self.ticket1 = BenefitTicket.objects.create(
            ticket_number="ATD-2026-00010",
            student=self.student1,
            category=self.cat_med,
            title="Bronchial Asthma Flare-up",
            description="Severe asthma exacerbation requiring medical rest.",
            start_date=today - datetime.timedelta(days=3),
            end_date=today - datetime.timedelta(days=1),
            declaration_confirmed=True,
            status=TicketStatus.SUBMITTED,
            calculated_deadline=timezone.now() + datetime.timedelta(days=3),
            assigned_lecturer=self.u_lec_cse
        )

    def test_document_id_generation(self):
        """Test unique MED-YYYY-NNNNN document ID sequence generation."""
        doc_id1 = generate_medical_document_id()
        self.assertTrue(doc_id1.startswith(f"MED-{timezone.now().year}-"))
        self.assertEqual(len(doc_id1), 14)

    def test_file_size_validation(self):
        """Test that files >10MB raise a ValidationError."""
        oversized = SimpleUploadedFile("large.pdf", b"X" * (11 * 1024 * 1024))
        with self.assertRaises(ValidationError):
            validate_medical_file_size(oversized)

        safe = SimpleUploadedFile("normal.pdf", b"X" * (2 * 1024 * 1024))
        try:
            validate_medical_file_size(safe)
        except ValidationError:
            self.fail("validate_medical_file_size raised ValidationError on 2MB file.")

    def test_create_medical_document_with_versioning(self):
        """Test document creation and version increment on re-upload."""
        pdf_bytes = make_dummy_pdf("Prescription test")
        file1 = SimpleUploadedFile("cert1.pdf", pdf_bytes, content_type="application/pdf")

        doc1 = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file1,
            uploaded_by=self.u_student1,
            document_type=MedicalDocumentType.MEDICAL_CERTIFICATE,
            auto_run_ocr=True
        )
        self.assertEqual(doc1.version, 1)
        self.assertTrue(doc1.is_latest)
        self.assertTrue(doc1.document_id.startswith("MED-"))

        # Second upload for the same ticket
        file2 = SimpleUploadedFile("cert2.pdf", pdf_bytes, content_type="application/pdf")
        doc2 = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file2,
            uploaded_by=self.u_student1,
            document_type=MedicalDocumentType.MEDICAL_CERTIFICATE,
            auto_run_ocr=True
        )
        doc1.refresh_from_db()
        self.assertEqual(doc2.version, 2)
        self.assertTrue(doc2.is_latest)
        self.assertFalse(doc1.is_latest)

    def test_ocr_provider_honest_uncertainty(self):
        """Test that provider inserts [Unclear] for ambiguous handwriting and marks low confidence."""
        provider = MockHandwritingOCRProvider()
        # Non-digital or handwriting document
        res = provider.process_document(b"minimal text", mime_type="application/pdf")
        self.assertTrue(res.is_success)
        self.assertTrue(res.has_unclear_tokens)
        self.assertIn("[Unclear", res.raw_text)

    def test_ocr_failure_recovery(self):
        """Test graceful failure when file is corrupted or rejected by provider."""
        provider = MockHandwritingOCRProvider()
        res = provider.process_document("corrupted_scan_file.pdf", mime_type="application/pdf")
        self.assertFalse(res.is_success)
        self.assertIn("rejected", res.error_message)

    def test_typeset_pdf_generator_disclaimer(self):
        """Test generated PDF contains the mandatory regulatory disclaimer banner."""
        pdf_bytes = make_dummy_pdf("Dr Note")
        file_obj = SimpleUploadedFile("doctor_note.pdf", pdf_bytes, content_type="application/pdf")
        doc = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file_obj,
            uploaded_by=self.u_student1,
            auto_run_ocr=True
        )
        ts_pdf = generate_medical_transcription_pdf(doc)
        self.assertIsNotNone(ts_pdf)

        # Inspect generated PDF with fitz
        ts_doc = fitz.open(stream=ts_pdf.read(), filetype="pdf")
        text_content = "\n".join(page.get_text() for page in ts_doc)
        ts_doc.close()

        self.assertIn("AI-assisted transcription", text_content)
        self.assertIn("not the original medical document", text_content)

    def test_save_reviewer_corrections(self):
        """Test that reviewer corrections update structured fields and re-typeset PDF."""
        pdf_bytes = make_dummy_pdf("Clinic receipt")
        file_obj = SimpleUploadedFile("receipt.pdf", pdf_bytes, content_type="application/pdf")
        doc = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file_obj,
            uploaded_by=self.u_student1,
            auto_run_ocr=True
        )

        corrections = {
            'patient_name': 'Aarav Sharma (Corrected)',
            'doctor_name': 'Dr. S. K. Gupta, MD',
            'hospital_or_clinic': 'Fortis Hospital',
            'diagnosis_wording': 'Acute Bronchitis (Human Verified)',
        }
        updated = save_reviewer_corrections(
            document=doc,
            reviewer_user=self.u_lec_cse,
            corrections_dict=corrections,
            final_text="Final human verified text.",
            notes="Corrected hospital name."
        )
        self.assertEqual(updated.patient_name, 'Aarav Sharma (Corrected)')
        self.assertEqual(updated.doctor_name, 'Dr. S. K. Gupta, MD')
        self.assertEqual(updated.final_transcription_text, 'Final human verified text.')
        self.assertTrue(updated.has_corrections)

    def test_human_verification_decision(self):
        """Test that authorized reviewer can mark document as VERIFIED with audit remarks."""
        pdf_bytes = make_dummy_pdf("Prescription test")
        file_obj = SimpleUploadedFile("rx.pdf", pdf_bytes, content_type="application/pdf")
        doc = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file_obj,
            uploaded_by=self.u_student1,
            auto_run_ocr=True
        )

        verified_doc = verify_medical_document(
            document=doc,
            reviewer_user=self.u_lec_cse,
            status=HumanVerificationStatus.VERIFIED,
            notes="Prescription verified with clinic registry."
        )
        self.assertEqual(verified_doc.human_verification_status, HumanVerificationStatus.VERIFIED)
        self.assertEqual(verified_doc.verified_by, self.u_lec_cse)
        self.assertIsNotNone(verified_doc.verified_at)

        # Check access log
        last_log = MedicalAccessLog.objects.filter(document=doc).first()
        self.assertEqual(last_log.action, MedicalAccessAction.VERIFY_DOCUMENT)

    def test_privacy_isolation_student(self):
        """Test that a student cannot view another student's medical document."""
        pdf_bytes = make_dummy_pdf("Student 1 Private Document")
        file_obj = SimpleUploadedFile("private.pdf", pdf_bytes, content_type="application/pdf")
        doc = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file_obj,
            uploaded_by=self.u_student1,
            auto_run_ocr=True
        )

        client = Client()
        # Student 1 (owner) can view
        client.force_login(self.u_student1)
        resp1 = client.get(reverse('medical:side_by_side_review', kwargs={'document_id': doc.document_id}))
        self.assertEqual(resp1.status_code, 200)

        # Student 2 cannot view (403 Forbidden)
        client.force_login(self.u_student2)
        resp2 = client.get(reverse('medical:side_by_side_review', kwargs={'document_id': doc.document_id}))
        self.assertEqual(resp2.status_code, 403)

    def test_privacy_isolation_event_coordinator(self):
        """Test that Event Coordinators are strictly forbidden (403) from accessing medical docs."""
        pdf_bytes = make_dummy_pdf("Private Medical Certificate")
        file_obj = SimpleUploadedFile("med.pdf", pdf_bytes, content_type="application/pdf")
        doc = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file_obj,
            uploaded_by=self.u_student1,
            auto_run_ocr=True
        )

        client = Client()
        client.force_login(self.u_coord)

        # Review UI access: 403
        resp_review = client.get(reverse('medical:side_by_side_review', kwargs={'document_id': doc.document_id}))
        self.assertEqual(resp_review.status_code, 403)

        # Download PDF: 403
        resp_pdf = client.get(reverse('medical:download_transcription_pdf', kwargs={'document_id': doc.document_id}))
        self.assertEqual(resp_pdf.status_code, 403)

        # Serve Scan: 403
        resp_scan = client.get(reverse('medical:serve_original_scan', kwargs={'document_id': doc.document_id}))
        self.assertEqual(resp_scan.status_code, 403)

    def test_privacy_isolation_unauthorized_lecturer(self):
        """Test that a lecturer from another department cannot access CSE student medical docs."""
        pdf_bytes = make_dummy_pdf("Medical Doc")
        file_obj = SimpleUploadedFile("med2.pdf", pdf_bytes, content_type="application/pdf")
        doc = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file_obj,
            uploaded_by=self.u_student1,
            auto_run_ocr=True
        )

        client = Client()
        # ECE Lecturer cannot access CSE student medical records
        client.force_login(self.u_lec_ece)
        resp = client.get(reverse('medical:side_by_side_review', kwargs={'document_id': doc.document_id}))
        self.assertEqual(resp.status_code, 403)

    def test_authorized_lecturer_and_hod_access(self):
        """Test that assigned CSE lecturer and CSE HOD have full review and verification access."""
        pdf_bytes = make_dummy_pdf("Medical Doc")
        file_obj = SimpleUploadedFile("med3.pdf", pdf_bytes, content_type="application/pdf")
        doc = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file_obj,
            uploaded_by=self.u_student1,
            auto_run_ocr=True
        )

        client = Client()
        # Assigned Lecturer
        client.force_login(self.u_lec_cse)
        resp_lec = client.get(reverse('medical:side_by_side_review', kwargs={'document_id': doc.document_id}))
        self.assertEqual(resp_lec.status_code, 200)

        # Department HOD
        client.force_login(self.u_hod_cse)
        resp_hod = client.get(reverse('medical:side_by_side_review', kwargs={'document_id': doc.document_id}))
        self.assertEqual(resp_hod.status_code, 200)

    def test_student_cannot_edit_or_verify(self):
        """Test that student cannot submit corrections or verification decisions."""
        pdf_bytes = make_dummy_pdf("Medical Doc")
        file_obj = SimpleUploadedFile("med4.pdf", pdf_bytes, content_type="application/pdf")
        doc = create_medical_document(
            ticket=self.ticket1,
            uploaded_file=file_obj,
            uploaded_by=self.u_student1,
            auto_run_ocr=True
        )

        client = Client()
        client.force_login(self.u_student1)

        # Attempt to save corrections
        resp_corr = client.post(reverse('medical:save_corrections', kwargs={'document_id': doc.document_id}), {
            'patient_name': 'Hacked Name'
        })
        self.assertEqual(resp_corr.status_code, 403)

        # Attempt to verify
        resp_ver = client.post(reverse('medical:verify_document', kwargs={'document_id': doc.document_id}), {
            'verification_status': HumanVerificationStatus.VERIFIED,
            'verification_notes': 'Self verified'
        })
        self.assertEqual(resp_ver.status_code, 403)
