import uuid
import hashlib
from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.validators import FileExtensionValidator
from core.models import Department
from academic.models import StudentProfile


class EventStatus(models.TextChoices):
    UPCOMING = 'UPCOMING', 'Upcoming'
    ONGOING = 'ONGOING', 'Ongoing'
    COMPLETED = 'COMPLETED', 'Completed'
    CANCELLED = 'CANCELLED', 'Cancelled'


class EventApprovalStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Draft'
    PENDING_APPROVAL = 'PENDING_APPROVAL', 'Pending HOD/Admin Approval'
    APPROVED = 'APPROVED', 'Approved'
    REJECTED = 'REJECTED', 'Rejected'


class EventType(models.TextChoices):
    HACKATHON = 'HACKATHON', 'Hackathon & Coding Contest'
    WORKSHOP = 'WORKSHOP', 'Technical Workshop / Bootcamp'
    SYMPOSIUM = 'SYMPOSIUM', 'Symposium'
    CONFERENCE = 'CONFERENCE', 'Academic Conference'
    COMPETITION = 'COMPETITION', 'Technical / Project Competition'
    SPORTS = 'SPORTS', 'Inter-Collegiate Sports'
    CULTURAL = 'CULTURAL', 'Cultural Festival'
    OTHER = 'OTHER', 'Other College Event'


class Event(models.Model):
    """
    Institution event managed by Event Coordinators, HOD, and Administrators.
    Provides authoritative event details and dates against which student participant
    lists are imported and verified.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    code = models.CharField(
        max_length=50,
        unique=True,
        help_text="Unique event code, e.g. EVT-2026-SIH01"
    )
    name = models.CharField(max_length=200, help_text="Official event title")
    event_type = models.CharField(
        max_length=30,
        choices=EventType.choices,
        default=EventType.HACKATHON
    )
    category = models.ForeignKey(
        'benefits.BenefitCategory',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='events',
        help_text="Linked benefit category for OD/Medical policy rules"
    )
    organizer = models.CharField(max_length=200, help_text="e.g. Department Coding Club, CSI, IEEE, ACM")
    institution = models.CharField(max_length=200, help_text="Host college, university or company")
    start_date = models.DateField(help_text="Event start date")
    end_date = models.DateField(help_text="Event end date")
    location = models.CharField(max_length=200, help_text="Venue or Online platform")
    description = models.TextField(help_text="Objectives, itinerary, and event overview")
    
    # Eligibility rules
    eligible_departments = models.ManyToManyField(
        Department,
        blank=True,
        related_name='eligible_events',
        help_text="Departments allowed to participate. Leave empty for all."
    )
    eligible_semesters = models.CharField(
        max_length=50,
        default="1,2,3,4,5,6,7,8",
        help_text="Comma-separated semesters eligible, e.g. '3,4,5,6'"
    )
    session_dates_periods = models.TextField(
        blank=True,
        help_text="Planned schedule slots or affected session dates (e.g. '2026-10-15: Periods 1-4; 2026-10-16: Full Day')"
    )

    event_status = models.CharField(
        max_length=20,
        choices=EventStatus.choices,
        default=EventStatus.UPCOMING
    )
    approval_status = models.CharField(
        max_length=30,
        choices=EventApprovalStatus.choices,
        default=EventApprovalStatus.APPROVED
    )

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='created_events'
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_events'
    )
    approved_at = models.DateTimeField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-start_date', 'name']
        indexes = [
            models.Index(fields=['code']),
            models.Index(fields=['start_date', 'end_date']),
            models.Index(fields=['approval_status']),
        ]

    def __str__(self):
        return f"{self.code} — {self.name} ({self.start_date})"

    @property
    def total_days(self):
        if self.start_date and self.end_date:
            return (self.end_date - self.start_date).days + 1
        return 1

    def is_department_eligible(self, dept):
        if not self.eligible_departments.exists():
            return True
        return self.eligible_departments.filter(id=dept.id).exists()

    def is_semester_eligible(self, sem):
        if not self.eligible_semesters:
            return True
        sems = [s.strip() for s in self.eligible_semesters.split(',') if s.strip()]
        return str(sem) in sems


class ImportFileType(models.TextChoices):
    PDF = 'PDF', 'PDF Document'
    EXCEL = 'EXCEL', 'Excel Spreadsheet (.xlsx)'
    CSV = 'CSV', 'Comma Separated Values (.csv)'


class ImportProcessingStatus(models.TextChoices):
    UPLOADED = 'UPLOADED', 'File Uploaded'
    PARSED = 'PARSED', 'Parsed & Preview Ready'
    COMMITTED = 'COMMITTED', 'Committed to Participants'
    FAILED = 'FAILED', 'Parsing / Processing Failed'
    CANCELLED = 'CANCELLED', 'Import Cancelled'


def validate_import_file_size(value):
    from django.core.exceptions import ValidationError
    limit_mb = 10
    if value.size > limit_mb * 1024 * 1024:
        raise ValidationError(f"Import file size exceeds maximum limit of {limit_mb}MB.")


class EventImportBatch(models.Model):
    """
    Import batch tracking uploaded participant lists (PDF, Excel, CSV),
    file hash integrity, extraction diagnostics, and coordinator certification.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    batch_id = models.CharField(
        max_length=50,
        unique=True,
        editable=False,
        help_text="Auto-generated: EIB-YYYY-NNNNN"
    )
    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name='import_batches'
    )
    file = models.FileField(
        upload_to='event_imports/%Y/%m/',
        validators=[
            FileExtensionValidator(allowed_extensions=['pdf', 'xlsx', 'csv']),
            validate_import_file_size
        ]
    )
    file_name = models.CharField(max_length=255)
    file_hash = models.CharField(
        max_length=64,
        help_text="SHA-256 hash to detect accidental duplicate uploads"
    )
    file_type = models.CharField(max_length=10, choices=ImportFileType.choices)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='uploaded_event_batches'
    )
    processing_status = models.CharField(
        max_length=30,
        choices=ImportProcessingStatus.choices,
        default=ImportProcessingStatus.UPLOADED
    )
    
    # Matching Metrics
    total_rows = models.PositiveIntegerField(default=0)
    matched_count = models.PositiveIntegerField(default=0)
    name_mismatch_count = models.PositiveIntegerField(default=0)
    not_found_count = models.PositiveIntegerField(default=0)
    duplicate_count = models.PositiveIntegerField(default=0)
    invalid_count = models.PositiveIntegerField(default=0)
    
    # Structured Data
    column_mapping = models.JSONField(
        default=dict,
        blank=True,
        help_text="Configurable column index or header mapping"
    )
    preview_data = models.JSONField(
        default=list,
        blank=True,
        help_text="Parsed rows with matching diagnostics prior to commit"
    )
    
    # Certification by Coordinator
    is_certified = models.BooleanField(
        default=False,
        help_text="Coordinator certifies validity of the participant list"
    )
    certified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='certified_event_batches'
    )
    certified_at = models.DateTimeField(null=True, blank=True)
    certification_notes = models.TextField(blank=True)

    committed_at = models.DateTimeField(null=True, blank=True)
    committed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='committed_event_batches'
    )
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.batch_id} — {self.event.name} ({self.file_name})"


class MatchingStatus(models.TextChoices):
    EXACT_MATCH = 'EXACT_MATCH', 'Exact Match (USN & Name Confirmed)'
    NAME_MISMATCH = 'NAME_MISMATCH', 'Name Mismatch (USN exists but Name differs)'
    MISSING_USN = 'MISSING_USN', 'Missing USN'
    INVALID_USN = 'INVALID_USN', 'Invalid USN Format'
    STUDENT_NOT_FOUND = 'STUDENT_NOT_FOUND', 'Student Not Found in Database'
    DUPLICATE_ENTRY = 'DUPLICATE_ENTRY', 'Duplicate USN in Import File'
    UNCERTAIN_MATCH = 'UNCERTAIN_MATCH', 'Uncertain Match (Ambiguous)'


class ParticipantSource(models.TextChoices):
    COORDINATOR_IMPORT_PDF = 'COORDINATOR_IMPORT_PDF', 'Coordinator PDF Import'
    COORDINATOR_IMPORT_EXCEL = 'COORDINATOR_IMPORT_EXCEL', 'Coordinator Excel Import'
    COORDINATOR_IMPORT_CSV = 'COORDINATOR_IMPORT_CSV', 'Coordinator CSV Import'
    MANUAL_ENTRY = 'MANUAL_ENTRY', 'Manual Coordinator Entry'
    STUDENT_CLAIM = 'STUDENT_CLAIM', 'Student Application Claim'


class VerificationStatus(models.TextChoices):
    PENDING_VERIFICATION = 'PENDING_VERIFICATION', 'Pending Verification'
    VERIFIED = 'VERIFIED', 'Verified by Coordinator'
    REJECTED = 'REJECTED', 'Rejected / Invalid'
    FLAGGED = 'FLAGGED', 'Flagged for Discrepancy'


class EventParticipant(models.Model):
    """
    Authoritative event participant record verified by Event Coordinator.
    Links directly to StudentProfile when matched by USN.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    event = models.ForeignKey(
        Event,
        on_delete=models.CASCADE,
        related_name='participants'
    )
    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='event_participations',
        help_text="Linked student profile if matched by USN"
    )
    usn = models.CharField(max_length=50, db_index=True, help_text="Extracted USN")
    student_name_in_source = models.CharField(max_length=255, help_text="Name found in file or submitted")
    match_status = models.CharField(
        max_length=30,
        choices=MatchingStatus.choices,
        default=MatchingStatus.EXACT_MATCH
    )
    name_mismatch_overridden = models.BooleanField(
        default=False,
        help_text="Coordinator reviewed and confirmed student identity despite source name spelling differences"
    )
    source_batch = models.ForeignKey(
        EventImportBatch,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='imported_participants'
    )
    participant_source = models.CharField(
        max_length=40,
        choices=ParticipantSource.choices,
        default=ParticipantSource.COORDINATOR_IMPORT_EXCEL
    )
    participation_dates = models.CharField(
        max_length=150,
        blank=True,
        help_text="e.g. '2026-10-15 to 2026-10-17' or specific dates"
    )
    sessions = models.CharField(
        max_length=150,
        blank=True,
        help_text="Sessions or periods attended (e.g. 'Full Day', 'Periods 1-4')"
    )
    participation_role = models.CharField(
        max_length=100,
        default="Participant",
        help_text="e.g. Participant, Finalist, Winner, Team Lead"
    )
    verification_status = models.CharField(
        max_length=30,
        choices=VerificationStatus.choices,
        default=VerificationStatus.VERIFIED
    )
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_participants'
    )
    verified_at = models.DateTimeField(null=True, blank=True)
    comments = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['usn']
        unique_together = ('event', 'usn')
        indexes = [
            models.Index(fields=['usn']),
            models.Index(fields=['verification_status']),
            models.Index(fields=['match_status']),
        ]

    def __str__(self):
        return f"{self.usn} — {self.student_name_in_source} ({self.event.code}) [{self.get_verification_status_display()}]"
