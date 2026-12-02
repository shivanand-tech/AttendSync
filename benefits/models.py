import uuid
from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.validators import FileExtensionValidator
from core.models import Department
from academic.models import StudentProfile, Subject
from attendance.models import ClassSession, AttendanceRecord


class BenefitCategoryType(models.TextChoices):
    ON_DUTY = 'ON_DUTY', 'On-Duty (Academic/Event)'
    MEDICAL = 'MEDICAL', 'Medical Absence'
    HOSPITALIZATION = 'HOSPITALIZATION', 'Hospitalization / Emergency'
    CORRECTION = 'CORRECTION', 'Attendance Correction'
    OTHER = 'OTHER', 'Other Institution Approved'


class DeadlineRuleType(models.TextChoices):
    PRE_EVENT = 'PRE_EVENT', 'Before Event Start'
    POST_RETURN = 'POST_RETURN', 'Working Days After Return'
    POST_EVENT = 'POST_EVENT', 'Working Days After Event End'
    FLEXIBLE_EXCEPTION = 'FLEXIBLE_EXCEPTION', 'Flexible Exception-Aware'


class TicketPriority(models.TextChoices):
    LOW = 'LOW', 'Low'
    NORMAL = 'NORMAL', 'Normal'
    HIGH = 'HIGH', 'High'
    URGENT = 'URGENT', 'Urgent / Emergency'


class TicketStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Draft'
    SUBMITTED = 'SUBMITTED', 'Submitted'
    UNDER_REVIEW = 'UNDER_REVIEW', 'Under Review'
    LECTURER_VERIFICATION = 'LECTURER_VERIFICATION', 'Lecturer Verification'
    COORDINATOR_VERIFICATION = 'COORDINATOR_VERIFICATION', 'Coordinator Verification'
    AWAITING_HOD_APPROVAL = 'AWAITING_HOD_APPROVAL', 'Awaiting HOD Approval'
    NEED_CLARIFICATION = 'NEED_CLARIFICATION', 'Need Clarification'
    EXCEPTION_REVIEW = 'EXCEPTION_REVIEW', 'Exception Review (Late/Emergency)'
    APPROVED = 'APPROVED', 'Approved'
    REJECTED = 'REJECTED', 'Rejected'
    ATTENDANCE_UPDATE_PENDING = 'ATTENDANCE_UPDATE_PENDING', 'Attendance Update Pending'
    ATTENDANCE_UPDATED = 'ATTENDANCE_UPDATED', 'Attendance Updated'
    CLOSED = 'CLOSED', 'Closed'
    APPEALED = 'APPEALED', 'Appealed'


class BenefitCategory(models.Model):
    """
    Configurable benefit categories created/managed by HOD/Admin.
    Deadlines are never hardcoded in views.
    """
    name = models.CharField(max_length=100, unique=True, help_text="e.g., Hackathon, Workshop, Medical Absence")
    code = models.CharField(max_length=30, unique=True, help_text="e.g., HACKATHON, WORKSHOP, MED_LEAVE")
    category_type = models.CharField(
        max_length=30,
        choices=BenefitCategoryType.choices,
        default=BenefitCategoryType.ON_DUTY
    )
    description = models.TextField(blank=True)
    standard_deadline_days = models.PositiveIntegerField(
        default=5,
        help_text="Standard working days allowed for submission"
    )
    deadline_rule = models.CharField(
        max_length=30,
        choices=DeadlineRuleType.choices,
        default=DeadlineRuleType.POST_RETURN
    )
    requires_lecturer_verification = models.BooleanField(
        default=True,
        help_text="Whether subject lecturer must verify attendance claim before HOD approval"
    )
    requires_document_upload = models.BooleanField(
        default=True,
        help_text="Whether supporting proof is strictly required"
    )
    max_days_allowed_per_semester = models.PositiveIntegerField(
        default=15,
        help_text="Policy cap on days claimable under this category"
    )
    allow_late_submission_with_exception = models.BooleanField(
        default=True,
        help_text="Allow submission after deadline with explicit exception reason for HOD review"
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='benefit_categories',
        help_text="Leave blank for college-wide category"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name_plural = "Benefit Categories"
        ordering = ['name']

    def __str__(self):
        dept_str = f" ({self.department.code})" if self.department else " (College-Wide)"
        return f"{self.name}{dept_str}"


def validate_file_size_and_type(value):
    from django.core.exceptions import ValidationError
    limit_mb = 5
    if value.size > limit_mb * 1024 * 1024:
        raise ValidationError(f"File size exceeds maximum limit of {limit_mb}MB.")


class BenefitTicket(models.Model):
    """
    Core benefit ticket generated server-side with unique format ATD-YYYY-NNNNN.
    Maintains complete status progression, verification notes, and decision fields.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket_number = models.CharField(
        max_length=30,
        unique=True,
        editable=False,
        help_text="Auto-generated: ATD-YYYY-NNNNN"
    )
    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.CASCADE,
        related_name='benefit_tickets'
    )
    category = models.ForeignKey(
        BenefitCategory,
        on_delete=models.PROTECT,
        related_name='tickets'
    )
    title = models.CharField(max_length=200, help_text="Short title of event or medical condition")
    organization_or_institution = models.CharField(
        max_length=200,
        blank=True,
        help_text="Organizing college/company, or hospital/clinic name"
    )
    description = models.TextField(help_text="Detailed description of reason / event / condition")
    start_date = models.DateField(help_text="Event/absence start date")
    end_date = models.DateField(help_text="Event/absence end date")
    periods_affected = models.CharField(
        max_length=100,
        blank=True,
        help_text="e.g. Periods 1-4, Full Day, or specific slot numbers"
    )
    affected_subjects = models.ManyToManyField(
        Subject,
        blank=True,
        related_name='affected_benefit_tickets',
        help_text="Subjects impacted during the claimed dates"
    )
    student_comments = models.TextField(blank=True)
    declaration_confirmed = models.BooleanField(
        default=False,
        help_text="Student confirms truthfulness of claim under college honor code"
    )

    # Phase 5: Event & Participant Integration
    linked_event = models.ForeignKey(
        'events.Event',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='benefit_tickets',
        help_text="Registered event in college calendar"
    )
    linked_participant = models.ForeignKey(
        'events.EventParticipant',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='benefit_tickets',
        help_text="Certified participant list record"
    )
    is_coordinator_verified = models.BooleanField(
        default=False,
        help_text="True if event coordinator confirmed student presence on official participant list"
    )
    coordinator_verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='coordinator_verified_tickets'
    )
    coordinator_verified_at = models.DateTimeField(null=True, blank=True)
    coordinator_comments = models.TextField(blank=True)

    # Workflow & Review Assignment
    priority = models.CharField(
        max_length=20,
        choices=TicketPriority.choices,
        default=TicketPriority.NORMAL
    )
    status = models.CharField(
        max_length=40,
        choices=TicketStatus.choices,
        default=TicketStatus.SUBMITTED
    )
    assigned_lecturer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_benefit_reviews'
    )
    assigned_coordinator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_coordinator_reviews'
    )

    # Deadlines & Exceptions
    calculated_deadline = models.DateTimeField(
        help_text="System-calculated submission deadline using working days"
    )
    is_late_submission = models.BooleanField(default=False)
    exception_requested = models.BooleanField(
        default=False,
        help_text="True if submitted late or emergency exception requested"
    )
    late_submission_reason = models.TextField(
        blank=True,
        help_text="Student's explanation if submitting past standard deadline"
    )
    exception_granted = models.BooleanField(
        default=False,
        help_text="Granted by HOD upon review"
    )
    exception_decision_notes = models.TextField(blank=True)

    # Reviewer & HOD Decisions
    lecturer_recommendation = models.CharField(
        max_length=30,
        blank=True,
        choices=[
            ('RECOMMENDED', 'Recommended for Approval'),
            ('NOT_RECOMMENDED', 'Not Recommended'),
            ('NEEDS_INFO', 'Needs Further Information'),
        ]
    )
    lecturer_comments = models.TextField(blank=True)
    lecturer_reviewed_at = models.DateTimeField(null=True, blank=True)
    lecturer_reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lecturer_reviewed_tickets'
    )

    hod_decision = models.CharField(
        max_length=30,
        blank=True,
        choices=[
            ('APPROVED', 'Approved'),
            ('REJECTED', 'Rejected'),
            ('EXCEPTION_APPROVED', 'Approved as Special Exception'),
            ('CLARIFICATION_REQUIRED', 'Clarification Required'),
        ]
    )
    hod_decision_reason = models.TextField(blank=True)
    hod_decided_at = models.DateTimeField(null=True, blank=True)
    hod_decision_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='hod_decided_tickets'
    )

    # Clarification workflow
    clarification_requested_notes = models.TextField(blank=True)
    clarification_response_notes = models.TextField(blank=True)
    clarification_responded_at = models.DateTimeField(null=True, blank=True)

    # Appeal workflow
    is_appealed = models.BooleanField(default=False)
    appeal_reason = models.TextField(blank=True)
    appeal_submitted_at = models.DateTimeField(null=True, blank=True)
    appeal_decision_notes = models.TextField(blank=True)
    appeal_decided_at = models.DateTimeField(null=True, blank=True)

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['ticket_number']),
            models.Index(fields=['status']),
            models.Index(fields=['student']),
            models.Index(fields=['start_date', 'end_date']),
        ]

    def __str__(self):
        return f"{self.ticket_number} - {self.student.usn} ({self.get_status_display()})"

    @property
    def total_days(self):
        if self.start_date and self.end_date:
            return (self.end_date - self.start_date).days + 1
        return 0

    @property
    def is_past_deadline(self):
        if self.calculated_deadline:
            return timezone.now() > self.calculated_deadline
        return False


class TicketDocument(models.Model):
    """
    Supporting evidence uploaded by student or staff.
    Maintains versioning to prevent accidental erasure of original evidence.
    """
    DOCUMENT_TYPES = [
        ('CERTIFICATE', 'Event Certificate / Participation Proof'),
        ('INVITATION', 'Official Invitation / Brochure'),
        ('MEDICAL_CERTIFICATE', 'Medical Certificate / Fitness Certificate'),
        ('HOSPITAL_DISCHARGE', 'Hospital Discharge Summary / Bill'),
        ('CLARIFICATION_PROOF', 'Clarification Supporting Document'),
        ('APPEAL_PROOF', 'Appeal Supporting Document'),
        ('OTHER', 'Other Supporting Evidence'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='documents'
    )
    document_type = models.CharField(max_length=30, choices=DOCUMENT_TYPES, default='OTHER')
    file = models.FileField(
        upload_to='benefit_documents/%Y/%m/',
        validators=[
            FileExtensionValidator(allowed_extensions=['pdf', 'png', 'jpg', 'jpeg']),
            validate_file_size_and_type
        ]
    )
    original_filename = models.CharField(max_length=255)
    file_size = models.PositiveIntegerField(help_text="File size in bytes", default=0)
    version = models.PositiveIntegerField(default=1, help_text="Evidence version number")
    description = models.CharField(max_length=255, blank=True)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-version', '-uploaded_at']

    def __str__(self):
        return f"{self.ticket.ticket_number} - {self.original_filename} (v{self.version})"


class TicketTimeline(models.Model):
    """
    Append-only audit trail tracking every status transition, review note,
    clarification, and adjustment. Never edited or deleted.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='timeline_entries'
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    action = models.CharField(max_length=100)
    previous_status = models.CharField(max_length=40, blank=True)
    new_status = models.CharField(max_length=40, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']

    def __str__(self):
        return f"[{self.created_at.strftime('%Y-%m-%d %H:%M')}] {self.ticket.ticket_number} - {self.action}"


class AttendanceAdjustment(models.Model):
    """
    Created automatically when HOD approves a BenefitTicket.
    Links approved sessions, records adjustment type (APPROVED_OD or EXCUSED_MEDICAL),
    and updates AttendanceRecord.adjustment_status non-destructively without
    altering physical_status.
    """
    ADJUSTMENT_TYPES = [
        ('APPROVED_OD', 'Approved On-Duty'),
        ('EXCUSED_MEDICAL', 'Excused Medical Absence'),
        ('CORRECTION', 'Direct Attendance Correction'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.OneToOneField(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='attendance_adjustment'
    )
    student = models.ForeignKey(
        StudentProfile,
        on_delete=models.CASCADE,
        related_name='benefit_attendance_adjustments'
    )
    adjustment_type = models.CharField(
        max_length=30,
        choices=ADJUSTMENT_TYPES,
        default='APPROVED_OD'
    )
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        related_name='approved_benefit_adjustments'
    )
    approved_at = models.DateTimeField(auto_now_add=True)
    reason = models.TextField()
    start_date = models.DateField()
    end_date = models.DateField()
    affected_sessions_count = models.PositiveIntegerField(default=0)
    policy_effect = models.CharField(
        max_length=255,
        default="Applied in Central Attendance Calculator as non-punitive benefit adjustment"
    )
    affected_records = models.ManyToManyField(
        AttendanceRecord,
        blank=True,
        related_name='linked_benefit_adjustments'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Adj for {self.ticket.ticket_number} ({self.get_adjustment_type_display()}) - {self.affected_sessions_count} sessions"


class TicketNotification(models.Model):
    """
    In-app notifications for ticket submission, reminders, clarification,
    and decision milestones.
    """
    recipient = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='ticket_notifications'
    )
    ticket = models.ForeignKey(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='notifications'
    )
    notification_type = models.CharField(
        max_length=50,
        choices=[
            ('SUBMITTED', 'Ticket Submitted'),
            ('DEADLINE_REMINDER', 'Deadline Approaching'),
            ('CLARIFICATION_REQUESTED', 'Clarification Requested'),
            ('CLARIFICATION_SUBMITTED', 'Clarification Submitted'),
            ('APPROVED', 'Ticket Approved'),
            ('REJECTED', 'Ticket Rejected'),
            ('ADJUSTMENT_APPLIED', 'Attendance Adjustment Applied'),
            ('APPEAL_SUBMITTED', 'Appeal Submitted'),
            ('APPEAL_DECIDED', 'Appeal Decided'),
        ]
    )
    title = models.CharField(max_length=200)
    message = models.TextField()
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Notification for {self.recipient.email}: {self.title}"


# =============================================================================
# Phase 9: Academic Holidays, Extensions, Medical Exceptions & Appeals
# =============================================================================

class AcademicHoliday(models.Model):
    """
    Institutional holiday calendar used by the Centralized Deadline Engine
    to skip non-working institutional dates when computing deadlines.
    """
    name = models.CharField(max_length=150)
    holiday_date = models.DateField(db_index=True)
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='department_holidays',
        help_text="Null denotes college-wide holiday across all departments"
    )
    description = models.CharField(max_length=255, blank=True)
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['holiday_date']
        unique_together = ('holiday_date', 'department')
        verbose_name = 'Academic Holiday'
        verbose_name_plural = 'Academic Holidays'

    def __str__(self):
        dept_prefix = f"[{self.department.code}] " if self.department else "[All] "
        return f"{dept_prefix}{self.name} ({self.holiday_date})"


class ExtensionStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending HOD/Admin Review'
    APPROVED = 'APPROVED', 'Extension Approved'
    REJECTED = 'REJECTED', 'Extension Rejected'


class DeadlineExtension(models.Model):
    """
    Formal deadline extension request and authorization record.
    Preserves original deadline and records complete audit trail.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.ForeignKey(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='deadline_extensions'
    )
    original_deadline = models.DateTimeField()
    requested_days = models.PositiveIntegerField(default=3)
    requested_deadline = models.DateTimeField()
    extended_deadline = models.DateTimeField(null=True, blank=True)
    reason = models.TextField(help_text="Justification for extension request")
    requestor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='requested_extensions'
    )
    status = models.CharField(
        max_length=20,
        choices=ExtensionStatus.choices,
        default=ExtensionStatus.PENDING,
        db_index=True
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_extensions'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    decision_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Extension for {self.ticket.ticket_number} ({self.get_status_display()})"


class MedicalExceptionCategory(models.TextChoices):
    HOSPITALIZATION = 'HOSPITALIZATION', 'Hospitalization / Inpatient Care'
    EMERGENCY_TREATMENT = 'EMERGENCY_TREATMENT', 'Emergency / Acute Medical Treatment'
    SERIOUS_ILLNESS = 'SERIOUS_ILLNESS', 'Serious Incapacitating Illness'
    COMMUNICABLE_DISEASE = 'COMMUNICABLE_DISEASE', 'Infectious / Quarantine Requirement'
    UNABLE_TO_SUBMIT = 'UNABLE_TO_SUBMIT', 'Medical Inability to Access System on Time'
    COMPASSIONATE_GROUNDS = 'COMPASSIONATE_GROUNDS', 'Other Exceptional Compassionate Grounds'


class ExceptionDecision(models.TextChoices):
    PENDING = 'PENDING', 'Pending Exception Review'
    GRANTED = 'GRANTED', 'Exception Granted'
    DENIED = 'DENIED', 'Exception Denied'


class MedicalExceptionCase(models.Model):
    """
    Dossier for late or emergency medical claims requiring exceptional case review.
    Guarantees serious medical cases are routed for human review instead of auto-rejection.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    ticket = models.OneToOneField(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='medical_exception_case'
    )
    exception_category = models.CharField(
        max_length=40,
        choices=MedicalExceptionCategory.choices,
        default=MedicalExceptionCategory.SERIOUS_ILLNESS
    )
    hospital_clinic_name = models.CharField(max_length=200, blank=True)
    admission_date = models.DateField(null=True, blank=True)
    discharge_date = models.DateField(null=True, blank=True)
    explanation = models.TextField(help_text="Detailed statement explaining delayed submission or emergency circumstance")
    decision = models.CharField(
        max_length=20,
        choices=ExceptionDecision.choices,
        default=ExceptionDecision.PENDING,
        db_index=True
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_medical_exceptions'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    decision_notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f"Exception Case: {self.ticket.ticket_number} ({self.get_exception_category_display()})"


class AppealStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending Review'
    UNDER_REVIEW = 'UNDER_REVIEW', 'Under Active Review'
    UPHELD = 'UPHELD', 'Appeal Upheld (Approved)'
    DISMISSED = 'DISMISSED', 'Appeal Dismissed (Rejected)'


class TicketAppeal(models.Model):
    """
    Formal student appeal against a rejected benefit application.
    Enforces 1 appeal per ticket, tracks appeal deadlines, and records full adjudication.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    appeal_number = models.CharField(max_length=50, unique=True, db_index=True)
    ticket = models.OneToOneField(
        BenefitTicket,
        on_delete=models.CASCADE,
        related_name='appeal_dossier'
    )
    student = models.ForeignKey(
        'academic.StudentProfile',
        on_delete=models.CASCADE,
        related_name='appeals'
    )
    appeal_reason = models.TextField(help_text="Student's grounds and justification for appeal")
    submitted_at = models.DateTimeField(auto_now_add=True)
    appeal_deadline = models.DateTimeField(help_text="Statutory deadline to submit an appeal post-rejection")
    assigned_reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='assigned_appeals'
    )
    status = models.CharField(
        max_length=30,
        choices=AppealStatus.choices,
        default=AppealStatus.PENDING,
        db_index=True
    )
    decision = models.CharField(
        max_length=20,
        blank=True,
        choices=[('UPHELD', 'Upheld / Approved'), ('DISMISSED', 'Dismissed / Rejected')]
    )
    decision_reason = models.TextField(blank=True)
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='decided_appeals'
    )
    decided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-submitted_at']

    def __str__(self):
        return f"{self.appeal_number} - Ticket {self.ticket.ticket_number} ({self.get_status_display()})"

