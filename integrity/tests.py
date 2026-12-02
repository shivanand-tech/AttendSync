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
from benefits.models import BenefitCategory, BenefitCategoryType, BenefitTicket, TicketStatus, TicketDocument
from integrity.models import (
    DocumentAnomalyReport,
    OfficialAccreditationCertificate,
    IntegrityAuditLog,
    RiskVerificationStatus,
    AnomalySeverity,
    HumanReviewOutcome,
    CertificateStatus,
)
from integrity.services.analyzer import extract_pdf_metadata, detect_metadata_anomalies
from integrity.services.consistency import evaluate_content_consistency
from integrity.services.duplicate_detector import compute_stream_hash, check_document_duplicates
from integrity.services.verification_engine import analyze_document_integrity, record_human_anomaly_review
from integrity.services.certificate_service import (
    issue_official_certificate,
    revoke_official_certificate,
    verify_certificate_by_code,
    verify_pdf_file_integrity,
    mask_identifier,
    mask_full_name,
)


def make_test_pdf(text="Sample Document", creator="", producer="", mod_date=""):
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 72), text, fontsize=12)
    meta = doc.metadata or {}
    if creator:
        meta['creator'] = creator
    if producer:
        meta['producer'] = producer
    if mod_date:
        meta['modDate'] = mod_date
    doc.set_metadata(meta)
    b = doc.tobytes()
    doc.close()
    return b


class IntegrityPhase7Tests(TestCase):
    def setUp(self):
        self.dept_cse = Department.objects.create(code="CSE", name="Computer Science")
        self.dept_ece = Department.objects.create(code="ECE", name="Electronics")

        self.cohort_cse = ClassSection.objects.create(
            department=self.dept_cse,
            semester=5,
            section="A",
            academic_year="2025-2026"
        )

        self.u_student1 = User.objects.create_user(
            username="student1", password="TestPass@123", role=UserRole.STUDENT, usn="1CS21CS001", full_name="Aarav Sharma", department=self.dept_cse
        )
        self.student1 = StudentProfile.objects.create(
            user=self.u_student1, usn="1CS21CS001", full_name="Aarav Sharma",
            department=self.dept_cse, class_section=self.cohort_cse
        )

        self.u_student2 = User.objects.create_user(
            username="student2", password="TestPass@123", role=UserRole.STUDENT, usn="1CS21CS002", full_name="Bhavana Rao", department=self.dept_cse
        )
        self.student2 = StudentProfile.objects.create(
            user=self.u_student2, usn="1CS21CS002", full_name="Bhavana Rao",
            department=self.dept_cse, class_section=self.cohort_cse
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

        self.cat_hackathon = BenefitCategory.objects.create(
            name="Hackathon Competition",
            code="HACKATHON_TEST",
            category_type=BenefitCategoryType.ON_DUTY,
            requires_document_upload=True
        )

        today = timezone.now().date()
        self.ticket1 = BenefitTicket.objects.create(
            ticket_number="ATD-2026-00050",
            student=self.student1,
            category=self.cat_hackathon,
            title="Smart India Hackathon 2026",
            description="National finalists competing in 36-hour hackathon.",
            start_date=today - datetime.timedelta(days=4),
            end_date=today - datetime.timedelta(days=2),
            declaration_confirmed=True,
            status=TicketStatus.APPROVED,
            calculated_deadline=timezone.now() + datetime.timedelta(days=3),
            assigned_lecturer=self.u_lec_cse
        )

    def test_pdf_metadata_extraction(self):
        """Test PDF metadata extractor retrieves properties accurately."""
        pdf_bytes = make_test_pdf(
            text="Official Hackathon Certificate",
            creator="Kyocera Scanner",
            producer="KDC PDF Engine"
        )
        meta = extract_pdf_metadata(pdf_bytes)
        self.assertEqual(meta['creator'], "Kyocera Scanner")
        self.assertEqual(meta['producer'], "KDC PDF Engine")
        self.assertEqual(meta['page_count'], 1)
        self.assertFalse(meta['is_encrypted'])

    def test_detect_suspect_editing_software(self):
        """Test detection of graphic design tools (Photoshop, Canva, Illustrator)."""
        pdf_bytes = make_test_pdf(
            text="Forged Certificate",
            creator="Adobe Photoshop 24.0",
            producer="Adobe PDF Library"
        )
        meta = extract_pdf_metadata(pdf_bytes)
        signals = detect_metadata_anomalies(meta)
        types = [s['type'] for s in signals]
        self.assertIn('SOFTWARE_EDIT_DETECTED', types)

    def test_content_consistency_usn_contradiction(self):
        """Test that document containing a different student's USN is flagged as critical."""
        # Student 1 is 1CS21CS001, document has 1CS21CS002
        doc_text = "Certificate awarded to participant with USN 1CS21CS002 for excellence."
        signals = evaluate_content_consistency(self.ticket1, extracted_text=doc_text)
        types = [s['type'] for s in signals]
        self.assertIn('USN_CONTRADICTION', types)
        crit_signals = [s for s in signals if s['severity'] == AnomalySeverity.CRITICAL]
        self.assertTrue(len(crit_signals) > 0)

    def test_content_consistency_name_contradiction(self):
        """Test that document with different person's name is flagged."""
        doc_text = "Medical Slip for Ramesh Kumar"
        fields = {'patient_name': 'Ramesh Kumar'}
        signals = evaluate_content_consistency(self.ticket1, extracted_text=doc_text, extracted_fields=fields)
        types = [s['type'] for s in signals]
        self.assertIn('NAME_CONTRADICTION', types)

    def test_duplicate_document_cross_student(self):
        """Test exact SHA-256 duplicate detection across different students."""
        file_bytes = make_test_pdf("Shared Hackathon Certificate")
        file_hash = compute_stream_hash(file_bytes)

        # Student 2 uploads this file on their ticket
        ticket2 = BenefitTicket.objects.create(
            ticket_number="ATD-2026-00051",
            student=self.student2,
            category=self.cat_hackathon,
            title="Smart India Hackathon",
            description="Team participant.",
            start_date=self.ticket1.start_date,
            end_date=self.ticket1.end_date,
            declaration_confirmed=True,
            status=TicketStatus.SUBMITTED,
            calculated_deadline=timezone.now() + datetime.timedelta(days=3)
        )
        DocumentAnomalyReport.objects.create(
            report_id="ANM-TEST-00099",
            ticket=ticket2,
            document_name="cert.pdf",
            file_hash=file_hash,
            file_size=len(file_bytes)
        )

        # Now student 1 tries to submit the identical file hash on ticket 1
        signals = check_document_duplicates(self.ticket1, file_hash=file_hash)
        types = [s['type'] for s in signals]
        self.assertIn('EXACT_DUPLICATE_CROSS_STUDENT', types)

    def test_full_anomaly_pipeline_execution(self):
        """Test complete analyze_document_integrity pipeline produces report and audit log."""
        file_bytes = make_test_pdf("Suspect Doc", creator="Canva Design Studio")
        report = analyze_document_integrity(
            ticket=self.ticket1,
            file_obj=io.BytesIO(file_bytes),
            document_name="canva_cert.pdf",
            document_source="Uploaded File",
            user=self.u_lec_cse
        )
        self.assertTrue(report.report_id.startswith("ANM-"))
        self.assertIn(report.status, [RiskVerificationStatus.NEEDS_REVIEW, RiskVerificationStatus.HIGH_PRIORITY_REVIEW])
        self.assertTrue(report.high_count >= 1)

        # Verify audit log was created
        audit_entry = IntegrityAuditLog.objects.filter(target_id=report.report_id).first()
        self.assertIsNotNone(audit_entry)
        self.assertEqual(audit_entry.action, "ANOMALY_SCAN_COMPLETED")

    def test_human_anomaly_review_workflow(self):
        """Test authorized human reviewer clearing anomalies with mandatory justification."""
        file_bytes = make_test_pdf("Normal file")
        report = analyze_document_integrity(
            ticket=self.ticket1,
            file_obj=io.BytesIO(file_bytes),
            document_name="doc.pdf"
        )
        reviewed = record_human_anomaly_review(
            report=report,
            reviewer_user=self.u_lec_cse,
            outcome=HumanReviewOutcome.CLEARED,
            notes="Contacted organizing university and verified certificate authenticity."
        )
        self.assertEqual(reviewed.status, RiskVerificationStatus.VERIFIED_BY_HUMAN)
        self.assertEqual(reviewed.human_outcome, HumanReviewOutcome.CLEARED)
        self.assertEqual(reviewed.reviewed_by, self.u_lec_cse)

    def test_issue_official_certificate_and_versioning(self):
        """Test official accreditation certificate generation, SHA-256 fingerprint, and versioning."""
        cert1 = issue_official_certificate(
            ticket=self.ticket1,
            hod_user=self.u_hod_cse,
            reason="Approved SIH finale accreditation."
        )
        self.assertTrue(cert1.certificate_id.startswith("CERT-"))
        self.assertEqual(cert1.version, 1)
        self.assertTrue(cert1.is_latest)
        self.assertEqual(cert1.status, CertificateStatus.VALID)
        self.assertEqual(len(cert1.sha256_hash), 64)
        self.assertTrue(cert1.official_file.storage.exists(cert1.official_file.name))

        # Re-issuing amends the certificate to v2 and supersedes v1 (Requirement 10)
        cert2 = issue_official_certificate(
            ticket=self.ticket1,
            hod_user=self.u_hod_cse,
            reason="Amended duration."
        )
        cert1.refresh_from_db()
        self.assertEqual(cert2.version, 2)
        self.assertTrue(cert2.is_latest)
        self.assertEqual(cert2.status, CertificateStatus.VALID)
        self.assertFalse(cert1.is_latest)
        self.assertEqual(cert1.status, CertificateStatus.SUPERSEDED)

    def test_cannot_issue_certificate_for_unapproved_ticket(self):
        """Test that certificates cannot be issued for draft or rejected tickets."""
        today = timezone.now().date()
        draft_ticket = BenefitTicket.objects.create(
            ticket_number="ATD-2026-00052",
            student=self.student1,
            category=self.cat_hackathon,
            title="Draft Application",
            description="Not yet approved.",
            start_date=today,
            end_date=today,
            declaration_confirmed=True,
            status=TicketStatus.SUBMITTED,
            calculated_deadline=timezone.now() + datetime.timedelta(days=3)
        )
        with self.assertRaises(ValidationError):
            issue_official_certificate(ticket=draft_ticket, hod_user=self.u_hod_cse)

    def test_certificate_revocation(self):
        """Test formal revocation of an official accreditation certificate."""
        cert = issue_official_certificate(ticket=self.ticket1, hod_user=self.u_hod_cse)
        revoked = revoke_official_certificate(
            certificate=cert,
            revoked_by_user=self.u_hod_cse,
            reason="Fraudulent participation proof discovered post-facto."
        )
        self.assertEqual(revoked.status, CertificateStatus.REVOKED)
        self.assertEqual(revoked.revoked_by, self.u_hod_cse)
        self.assertIn("Fraudulent", revoked.revocation_reason)

    def test_public_qr_verification_lookup_and_masking(self):
        """Test public verification endpoint returns masked student details without health data."""
        cert = issue_official_certificate(ticket=self.ticket1, hod_user=self.u_hod_cse)
        result = verify_certificate_by_code(cert.verification_code)
        self.assertTrue(result['is_found'])
        self.assertEqual(result['certificate_id'], cert.certificate_id)
        self.assertEqual(result['status'], CertificateStatus.VALID)
        self.assertIn("***", result['masked_student_usn'])
        self.assertIn("***", result['masked_student_name'])

        # Invalid token lookup
        bad_result = verify_certificate_by_code("non_existent_token_123")
        self.assertFalse(bad_result['is_found'])
        self.assertEqual(bad_result['status'], CertificateStatus.INVALID)

    def test_pdf_hash_integrity_checker(self):
        """Test cryptographic hash matching: genuine vs tampered."""
        cert = issue_official_certificate(ticket=self.ticket1, hod_user=self.u_hod_cse)
        genuine_bytes = cert.official_file.read()

        # 1. Genuine match
        res_genuine = verify_pdf_file_integrity(
            SimpleUploadedFile("cert.pdf", genuine_bytes),
            expected_certificate_id=cert.certificate_id
        )
        self.assertTrue(res_genuine['match'])
        self.assertEqual(res_genuine['status'], 'VERIFIED_GENUINE_MATCH')

        # 2. Tampered file (modified single byte)
        tampered_bytes = genuine_bytes + b"tampered_extra_bytes"
        res_tampered = verify_pdf_file_integrity(
            SimpleUploadedFile("cert.pdf", tampered_bytes),
            expected_certificate_id=cert.certificate_id
        )
        self.assertFalse(res_tampered['match'])
        self.assertEqual(res_tampered['status'], 'TAMPERED_HASH_MISMATCH')

    def test_integrity_audit_log_immutability(self):
        """Test that IntegrityAuditLog entries cannot be modified or deleted."""
        entry = IntegrityAuditLog.objects.create(
            action="TEST_ACTION",
            target_model="TestModel",
            target_id="123",
            reason="Security test"
        )
        with self.assertRaises(ValidationError):
            entry.reason = "Modified Reason"
            entry.save()

        with self.assertRaises(ValidationError):
            entry.delete()

    def test_privacy_isolation_event_coordinator_blocked(self):
        """Test that Event Coordinators are strictly forbidden (403) from integrity reports."""
        file_bytes = make_test_pdf("Test Doc")
        report = analyze_document_integrity(ticket=self.ticket1, file_obj=io.BytesIO(file_bytes))

        client = Client()
        client.force_login(self.u_coord)
        resp = client.get(reverse('integrity:anomaly_report_detail', kwargs={'report_id': report.report_id}))
        self.assertEqual(resp.status_code, 403)

    def test_cross_student_isolation(self):
        """Test that a student cannot view another student's anomaly report."""
        file_bytes = make_test_pdf("Student 1 Doc")
        report = analyze_document_integrity(ticket=self.ticket1, file_obj=io.BytesIO(file_bytes))

        client = Client()
        # Student 1 (owner) can view
        client.force_login(self.u_student1)
        resp1 = client.get(reverse('integrity:anomaly_report_detail', kwargs={'report_id': report.report_id}))
        self.assertEqual(resp1.status_code, 200)

        # Student 2 receives 403 Forbidden
        client.force_login(self.u_student2)
        resp2 = client.get(reverse('integrity:anomaly_report_detail', kwargs={'report_id': report.report_id}))
        self.assertEqual(resp2.status_code, 403)
