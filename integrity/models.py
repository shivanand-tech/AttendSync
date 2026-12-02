import uuid
from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.exceptions import ValidationError

from core.models import Department
from academic.models import StudentProfile
from benefits.models import BenefitTicket


class RiskVerificationStatus(models.TextChoices):
    NOT_CHECKED = 'NOT_CHECKED', 'Not Checked'
    PROCESSING = 'PROCESSING', 'Processing Anomaly Scan'
    NO_ISSUES_DETECTED = 'NO_ISSUES_DETECTED', 'No Issues Detected'
    NEEDS_REVIEW = 'NEEDS_REVIEW', 'Needs Review'
    HIGH_PRIORITY_REVIEW = 'HIGH_PRIORITY_REVIEW', 'High-Priority Review'
    VERIFIED_BY_HUMAN = 'VERIFIED_BY_HUMAN', 'Verified by Human'
    VERIFICATION_FAILED = 'VERIFICATION_FAILED', 'Verification Failed'


class AnomalySeverity(models.TextChoices):
    LOW = 'LOW', 'Low'
    MEDIUM = 'MEDIUM', 'Medium'
    HIGH = 'HIGH', 'High'
    CRITICAL = 'CRITICAL', 'Critical'


class HumanReviewOutcome(models.TextChoices):
    PENDING = 'PENDING', 'Pending Review'
    CLEARED = 'CLEARED', 'Cleared & Verified Genuine'
    FLAGGED = 'FLAGGED', 'Flagged with Caution'
    ESCALATED_HOD = 'ESCALATED_HOD', 'Escalated to HOD for Exception Evaluation'
    REJECTED = 'REJECTED', 'Rejected (Suspected Inconsistency/Tampering)'


class CertificateStatus(models.TextChoices):
    VALID = 'VALID', 'Officially Valid'
    REVOKED = 'REVOKED', 'Revoked / Annulled'
    SUPERSEDED = 'SUPERSEDED', 'Superseded by Newer Version'
    INVALID = 'INVALID', 'Invalid / Unrecognized'


class DocumentAnomalyReport(models.Model):
    """
    Multi-layered document verification and anomaly detection report.
    Flags metadata inconsistencies, graphic software traces, font shifts,
    date conflicts, and duplicate file reuse across tickets without claiming
    definitive proof of fraud (Requirement 2 & 5).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    report_id = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
        help_text="Auto-generated: ANM-YYYY-NNNNN"
    )
    ticket = models.ForeignKey(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='anomaly_reports',
        help_text="Claim ticket associated with the analyzed document"
    )
    document_name = models.CharField(max_length=255)
    document_source = models.CharField(
        max_length=100,
        default="Ticket Evidence",
        help_text="Source identifier (e.g. Primary Evidence, Medical Doc, etc.)"
    )
    file_hash = models.CharField(max_length=64, help_text="SHA-256 fingerprint")
    file_size = models.PositiveIntegerField(default=0)

    # PDF Metadata Extraction (Requirement 1)
    pdf_metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Extracted metadata: creator, producer, dates, page count, images, fonts"
    )

    # Detected Anomaly Signals (Requirement 2, 3, 4)
    # Format: [{"type": "...", "severity": "HIGH", "title": "...", "description": "...", "detail": "..."}]
    detected_signals = models.JSONField(
        default=list,
        blank=True,
        help_text="List of structured anomaly indicators and consistency discrepancies"
    )

    # Aggregated Signal Counts & Risk Status (Requirement 5)
    status = models.CharField(
        max_length=30,
        choices=RiskVerificationStatus.choices,
        default=RiskVerificationStatus.NOT_CHECKED
    )
    critical_count = models.PositiveIntegerField(default=0)
    high_count = models.PositiveIntegerField(default=0)
    medium_count = models.PositiveIntegerField(default=0)
    low_count = models.PositiveIntegerField(default=0)

    # Human Review Layer (Requirement 6)
    human_outcome = models.CharField(
        max_length=30,
        choices=HumanReviewOutcome.choices,
        default=HumanReviewOutcome.PENDING
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_anomaly_reports'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(
        blank=True,
        help_text="Mandatory human justification explaining clearance, caution, or rejection"
    )
    escalated_to_hod = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['report_id']),
            models.Index(fields=['ticket']),
            models.Index(fields=['file_hash']),
            models.Index(fields=['status']),
            models.Index(fields=['human_outcome']),
        ]

    def __str__(self):
        return f"{self.report_id} — {self.ticket.ticket_number} ({self.get_status_display()})"

    @property
    def total_signals_count(self):
        return self.critical_count + self.high_count + self.medium_count + self.low_count

    @property
    def has_anomalies(self):
        return self.total_signals_count > 0


class OfficialAccreditationCertificate(models.Model):
    """
    Official institutional attendance accreditation document generated ONLY after
    authorized approval (Requirement 7).
    Features cryptographically verifiable SHA-256 hash, QR verification token,
    institutional watermark, and immutable versioning.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    certificate_id = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
        help_text="Auto-generated: CERT-YYYY-NNNNN"
    )
    verification_code = models.CharField(
        max_length=64,
        unique=True,
        editable=False,
        db_index=True,
        help_text="Cryptographic random token for tamper-proof public verification"
    )
    ticket = models.ForeignKey(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='official_certificates'
    )
    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.PROTECT,
        related_name='official_certificates'
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.PROTECT,
        related_name='official_certificates'
    )

    # Approved Claim Summary (Sanitized: NO confidential medical diagnoses!)
    category_name = models.CharField(max_length=150)
    event_or_ref_name = models.CharField(max_length=255, blank=True)
    approved_start_date = models.DateField()
    approved_end_date = models.DateField()
    approved_periods = models.CharField(max_length=100, default="All Scheduled Periods")
    total_days = models.PositiveIntegerField(default=1)

    # Issuing Authority & Decision
    hod_approver = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='issued_certificates'
    )
    approved_at = models.DateTimeField(default=timezone.now)
    issue_timestamp = models.DateTimeField(auto_now_add=True)

    # Document Lifecycle & Versioning (Requirement 10)
    version = models.PositiveIntegerField(default=1)
    is_latest = models.BooleanField(default=True)
    status = models.CharField(
        max_length=20,
        choices=CertificateStatus.choices,
        default=CertificateStatus.VALID
    )

    # Anti-Tampering & Cryptographic Integrity (Requirement 9)
    official_file = models.FileField(upload_to='official_certificates/%Y/%m/')
    sha256_hash = models.CharField(
        max_length=64,
        help_text="SHA-256 hash of the generated official PDF"
    )
    generator_version = models.CharField(max_length=100, default="AttendSync Anti-Tamper Engine v1.0")
    watermark_text = models.CharField(
        max_length=200,
        default="OFFICIAL ATTENDANCE ACCREDITATION — ATTENDSYNC INSTITUTIONAL REGISTRY"
    )

    # Revocation Management (Requirement 10)
    revocation_reason = models.TextField(blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='revoked_certificates'
    )
    revoked_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-version', '-created_at']
        indexes = [
            models.Index(fields=['certificate_id']),
            models.Index(fields=['verification_code']),
            models.Index(fields=['ticket']),
            models.Index(fields=['student']),
            models.Index(fields=['sha256_hash']),
            models.Index(fields=['status']),
        ]

    def __str__(self):
        return f"{self.certificate_id} (v{self.version}) — {self.student.usn} [{self.get_status_display()}]"

    @property
    def is_valid(self):
        return self.status == CertificateStatus.VALID

    @property
    def is_revoked(self):
        return self.status == CertificateStatus.REVOKED

    @property
    def is_superseded(self):
        return self.status == CertificateStatus.SUPERSEDED


class IntegrityAuditLog(models.Model):
    """
    Append-only, tamper-evident audit log for document integrity actions (Requirement 11).
    Protected against application-level editing and deletion.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    timestamp = models.DateTimeField(auto_now_add=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='integrity_audit_entries'
    )
    action = models.CharField(max_length=60)
    target_model = models.CharField(max_length=100)
    target_id = models.CharField(max_length=100)
    reason = models.TextField(blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.CharField(max_length=255, blank=True)
    details = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ['-timestamp']

    def __str__(self):
        actor_name = self.actor.display_name if self.actor else "System"
        return f"[{self.timestamp.strftime('%Y-%m-%d %H:%M')}] {actor_name} — {self.action} on {self.target_model}:{self.target_id}"

    def save(self, *args, **kwargs):
        # Guarantee append-only behavior: disallow updates to existing records
        if not self._state.adding and self.pk and IntegrityAuditLog.objects.filter(pk=self.pk).exists():
            raise ValidationError("IntegrityAuditLog entries are append-only and cannot be altered.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValidationError("IntegrityAuditLog entries are permanent and cannot be deleted.")
