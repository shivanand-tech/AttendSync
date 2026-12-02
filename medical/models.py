import uuid
import hashlib
from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.validators import FileExtensionValidator
from django.core.exceptions import ValidationError
from academic.models import StudentProfile
from benefits.models import BenefitTicket


class MedicalDocumentType(models.TextChoices):
    PRESCRIPTION = 'PRESCRIPTION', 'Handwritten Prescription'
    MEDICAL_CERTIFICATE = 'MEDICAL_CERTIFICATE', 'Medical Certificate / Rest Slip'
    DOCTOR_NOTE = 'DOCTOR_NOTE', 'Doctor Clinical Note'
    ADMISSION_LETTER = 'ADMISSION_LETTER', 'Hospital Admission Letter'
    DISCHARGE_SUMMARY = 'DISCHARGE_SUMMARY', 'Discharge Summary'
    LAB_REPORT = 'LAB_REPORT', 'Clinical / Laboratory Report'
    OTHER = 'OTHER', 'Other Medical Document'


class OCRProcessingStatus(models.TextChoices):
    PENDING = 'PENDING', 'Queued for OCR Processing'
    PROCESSING = 'PROCESSING', 'Processing Document'
    COMPLETED = 'COMPLETED', 'Transcription Complete'
    LOW_CONFIDENCE = 'LOW_CONFIDENCE', 'Low Confidence — Manual Verification Required'
    FAILED = 'FAILED', 'OCR Extraction Failed'


class HumanVerificationStatus(models.TextChoices):
    UNREVIEWED = 'UNREVIEWED', 'Pending Human Review'
    IN_REVIEW = 'IN_REVIEW', 'Under Human Review'
    VERIFIED = 'VERIFIED', 'Human Verified & Confirmed'
    REJECTED = 'REJECTED', 'Rejected / Invalid Evidence'
    CLARIFICATION_REQUESTED = 'CLARIFICATION_REQUESTED', 'Clarification Requested'


def validate_medical_file_size(value):
    limit_mb = 10
    if value.size > limit_mb * 1024 * 1024:
        raise ValidationError(f"Medical file size exceeds limit of {limit_mb}MB.")


class MedicalDocument(models.Model):
    """
    Evidence-grade medical document model with versioning, private storage,
    raw scan preservation, AI transcription fields, and human review layer.
    This is an assistive transcription tool, not a medical diagnosis system.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document_id = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
        help_text="Auto-generated: MED-YYYY-NNNNN"
    )
    ticket = models.ForeignKey(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='medical_documents',
        help_text="Linked benefit application ticket"
    )
    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.CASCADE,
        related_name='medical_documents'
    )
    document_type = models.CharField(
        max_length=40,
        choices=MedicalDocumentType.choices,
        default=MedicalDocumentType.MEDICAL_CERTIFICATE
    )
    
    # Original Scanned Document Preservation
    original_file = models.FileField(
        upload_to='private/medical_docs/%Y/%m/',
        validators=[
            FileExtensionValidator(allowed_extensions=['pdf', 'png', 'jpg', 'jpeg']),
            validate_medical_file_size
        ]
    )
    original_filename = models.CharField(max_length=255)
    file_hash = models.CharField(max_length=64, help_text="SHA-256 integrity hash")
    file_size = models.PositiveIntegerField(default=0)
    version = models.PositiveIntegerField(default=1, help_text="Document version sequence")
    is_latest = models.BooleanField(default=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='uploaded_medical_docs'
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    # Provider-Independent OCR State
    ocr_status = models.CharField(
        max_length=30,
        choices=OCRProcessingStatus.choices,
        default=OCRProcessingStatus.PENDING
    )
    ocr_provider = models.CharField(max_length=100, default="AttendSync Multimodal OCR Engine")
    raw_extracted_text = models.TextField(blank=True, help_text="Raw OCR transcription verbatim")
    ocr_confidence = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0.0,
        help_text="Overall OCR confidence percentage (0.0 to 100.0%)"
    )
    has_unclear_tokens = models.BooleanField(default=False, help_text="True if [Unclear] markers are present")
    ocr_processed_at = models.DateTimeField(null=True, blank=True)
    ocr_error_message = models.TextField(blank=True)

    # Structured Extracted Fields (Strict Accuracy: Never guessed, uses [Unclear] if illegible)
    patient_name = models.CharField(max_length=200, blank=True)
    patient_name_confidence = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    document_date = models.DateField(null=True, blank=True)
    doctor_name = models.CharField(max_length=200, blank=True)
    doctor_name_confidence = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    hospital_or_clinic = models.CharField(max_length=200, blank=True)
    hospital_confidence = models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    diagnosis_wording = models.TextField(blank=True, help_text="Transcribed diagnosis phrase verbatim or [Unclear]")
    recommended_rest_start = models.DateField(null=True, blank=True)
    recommended_rest_end = models.DateField(null=True, blank=True)
    admission_date = models.DateField(null=True, blank=True)
    discharge_date = models.DateField(null=True, blank=True)
    medications_wording = models.TextField(blank=True)
    signature_stamp_detected = models.BooleanField(
        default=False,
        help_text="Visual indicator only — does not imply authenticity"
    )

    # Human Verification & Correction Layer (Side-by-Side Review)
    human_verification_status = models.CharField(
        max_length=30,
        choices=HumanVerificationStatus.choices,
        default=HumanVerificationStatus.UNREVIEWED
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_medical_docs'
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    reviewer_corrections = models.JSONField(
        default=dict,
        blank=True,
        help_text="Dictionary of human corrections applied to extracted fields"
    )
    final_transcription_text = models.TextField(
        blank=True,
        help_text="Human-verified final transcription for official records"
    )
    verification_notes = models.TextField(blank=True)

    # Generated Typeset Medical PDF (Requirement 6)
    transcription_pdf = models.FileField(
        upload_to='private/medical_transcriptions/%Y/%m/',
        null=True,
        blank=True
    )
    transcription_pdf_generated_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-version', '-created_at']
        indexes = [
            models.Index(fields=['document_id']),
            models.Index(fields=['ticket']),
            models.Index(fields=['student']),
            models.Index(fields=['ocr_status']),
            models.Index(fields=['human_verification_status']),
        ]

    def __str__(self):
        return f"{self.document_id} (v{self.version}) — {self.student.usn} [{self.get_document_type_display()}]"

    @property
    def is_image(self):
        ext = self.original_filename.split('.')[-1].lower() if self.original_filename else ""
        return ext in ['png', 'jpg', 'jpeg']

    @property
    def is_pdf(self):
        ext = self.original_filename.split('.')[-1].lower() if self.original_filename else ""
        return ext == 'pdf'

    @property
    def has_corrections(self):
        return bool(self.reviewer_corrections)


class MedicalAccessAction(models.TextChoices):
    VIEW_SCAN = 'VIEW_SCAN', 'Viewed Original Scan'
    VIEW_TRANSCRIPTION = 'VIEW_TRANSCRIPTION', 'Viewed AI Transcription'
    EDIT_CORRECTION = 'EDIT_CORRECTION', 'Edited Transcription Field'
    VERIFY_DOCUMENT = 'VERIFY_DOCUMENT', 'Verified Medical Document'
    REJECT_DOCUMENT = 'REJECT_DOCUMENT', 'Rejected Medical Evidence'
    DOWNLOAD_ORIGINAL = 'DOWNLOAD_ORIGINAL', 'Downloaded Original File'
    DOWNLOAD_PDF = 'DOWNLOAD_PDF', 'Downloaded Typeset Transcription PDF'
    RETRY_OCR = 'RETRY_OCR', 'Retried OCR Processing'


class MedicalAccessLog(models.Model):
    """
    Strict medical privacy audit trail (Requirement 8).
    Every access, view, download, or edit of medical evidence is logged.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    document = models.ForeignKey(
        MedicalDocument,
        on_delete=models.CASCADE,
        related_name='access_logs'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True
    )
    action = models.CharField(max_length=40, choices=MedicalAccessAction.choices)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    notes = models.CharField(max_length=255, blank=True)
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        user_str = self.user.display_name if self.user else "Anonymous"
        return f"[{self.timestamp.strftime('%Y-%m-%d %H:%M')}] {user_str} - {self.action} on {self.document.document_id}"
