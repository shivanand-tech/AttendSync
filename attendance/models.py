from decimal import Decimal
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class CalculationRule(models.TextChoices):
    COUNT_AS_PRESENT = 'COUNT_AS_PRESENT', 'Count as Present in Numerator'
    EXCLUDE_FROM_DENOMINATOR = 'EXCLUDE_FROM_DENOMINATOR', 'Exclude Absence from Denominator'
    SEPARATE_ONLY = 'SEPARATE_ONLY', 'Display Separately Only (Not Counted)'


class AttendancePolicy(models.Model):
    """
    Configurable attendance calculation rules per college/department policy.
    Ensures calculations never guess or invent college rules.
    """
    department = models.OneToOneField(
        'core.Department',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='attendance_policy',
        help_text="Leave blank to set as college-wide default policy."
    )
    min_attendance_pct = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('85.00'),
        help_text="Official college minimum attendance requirement percentage (e.g. 85.00%)"
    )
    od_calculation_rule = models.CharField(
        max_length=35,
        choices=CalculationRule.choices,
        default=CalculationRule.COUNT_AS_PRESENT,
        help_text="Policy for eligible On-Duty (OD) benefits"
    )
    medical_calculation_rule = models.CharField(
        max_length=35,
        choices=CalculationRule.choices,
        default=CalculationRule.EXCLUDE_FROM_DENOMINATOR,
        help_text="Policy for approved medical hospitalization / excused absences"
    )
    healthy_threshold = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('90.00'),
        help_text="UI threshold for Healthy status band"
    )
    warning_threshold = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal('75.00'),
        help_text="UI threshold below which is Critical shortage"
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'Attendance Policy'
        verbose_name_plural = 'Attendance Policies'

    def __str__(self):
        dept_str = self.department.code if self.department else "College Default"
        return f"Policy [{dept_str}] - Min: {self.min_attendance_pct}% | OD: {self.get_od_calculation_rule_display()}"


class SessionType(models.TextChoices):
    REGULAR = 'REGULAR', 'Regular Lecture'
    LAB = 'LAB', 'Laboratory Session'
    TUTORIAL = 'TUTORIAL', 'Tutorial'
    EXTRA = 'EXTRA', 'Extra / Remedial Class'


class SessionStatus(models.TextChoices):
    DRAFT = 'DRAFT', 'Draft (Unsubmitted)'
    CONDUCTED = 'CONDUCTED', 'Conducted & Submitted'
    CANCELLED = 'CANCELLED', 'Cancelled'


class ClassSession(models.Model):
    """
    An individual class session conducted by a lecturer for a subject and section.
    Only conducted sessions count toward official attendance denominator.
    """
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        related_name='sessions'
    )
    subject = models.ForeignKey(
        'academic.Subject',
        on_delete=models.PROTECT,
        related_name='sessions'
    )
    class_section = models.ForeignKey(
        'academic.ClassSection',
        on_delete=models.PROTECT,
        related_name='sessions'
    )
    semester = models.PositiveSmallIntegerField(default=1)
    section = models.CharField(max_length=10, default='A')
    academic_year = models.CharField(max_length=20, default='2025-2026')
    lecturer = models.ForeignKey(
        'academic.LecturerProfile',
        on_delete=models.PROTECT,
        related_name='conducted_sessions'
    )
    date = models.DateField(db_index=True)
    period_number = models.PositiveSmallIntegerField(
        default=1,
        help_text="Period/Slot sequence number (1-10)"
    )
    session_type = models.CharField(
        max_length=20,
        choices=SessionType.choices,
        default=SessionType.REGULAR
    )
    status = models.CharField(
        max_length=20,
        choices=SessionStatus.choices,
        default=SessionStatus.CONDUCTED,
        db_index=True
    )
    topics_covered = models.TextField(blank=True, default="")
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_sessions'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-period_number']
        unique_together = ('class_section', 'subject', 'date', 'period_number')
        verbose_name = 'Class Session'
        verbose_name_plural = 'Class Sessions'

    def clean(self):
        if self.class_section:
            self.semester = self.class_section.semester
            self.section = self.class_section.section
            self.academic_year = self.class_section.academic_year
            if not self.department_id:
                self.department = self.class_section.department

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    @property
    def is_eligible_for_attendance(self):
        return self.status == SessionStatus.CONDUCTED

    def __str__(self):
        return f"{self.subject.code} - {self.class_section.display_name} [{self.date} Slot {self.period_number}]"


class PhysicalAttendance(models.TextChoices):
    PRESENT = 'PRESENT', 'Present'
    ABSENT = 'ABSENT', 'Absent'


class AdjustmentStatus(models.TextChoices):
    NONE = 'NONE', 'No Adjustment'
    APPROVED_OD = 'APPROVED_OD', 'Approved On-Duty Benefit'
    EXCUSED_MEDICAL = 'EXCUSED_MEDICAL', 'Excused Medical Absence'


class AttendanceRecord(models.Model):
    """
    Physical attendance and separate benefit adjustment record per student per session.
    Never overwrites original physical attendance when an adjustment is approved.
    """
    session = models.ForeignKey(
        ClassSession,
        on_delete=models.CASCADE,
        related_name='records'
    )
    student = models.ForeignKey(
        'academic.StudentProfile',
        on_delete=models.CASCADE,
        related_name='attendance_records'
    )
    physical_status = models.CharField(
        max_length=15,
        choices=PhysicalAttendance.choices,
        default=PhysicalAttendance.PRESENT,
        help_text="Original physical attendance captured in class"
    )
    adjustment_status = models.CharField(
        max_length=25,
        choices=AdjustmentStatus.choices,
        default=AdjustmentStatus.NONE,
        help_text="Authorized benefit adjustment kept separate from physical attendance"
    )
    adjustment_reason = models.TextField(blank=True, default="")
    adjustment_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='authorized_adjustments'
    )
    adjustment_at = models.DateTimeField(null=True, blank=True)
    remarks = models.CharField(max_length=255, blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['student__usn']
        unique_together = ('session', 'student')
        verbose_name = 'Attendance Record'
        verbose_name_plural = 'Attendance Records'

    @property
    def is_physically_present(self):
        return self.physical_status == PhysicalAttendance.PRESENT

    @property
    def has_od_adjustment(self):
        return self.adjustment_status == AdjustmentStatus.APPROVED_OD

    @property
    def has_medical_adjustment(self):
        return self.adjustment_status == AdjustmentStatus.EXCUSED_MEDICAL

    def __str__(self):
        return f"{self.student.usn} | {self.session.subject.code} on {self.session.date}: {self.physical_status} (Adj: {self.adjustment_status})"


class CorrectionStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending HOD Review'
    APPROVED = 'APPROVED', 'Approved by HOD'
    REJECTED = 'REJECTED', 'Rejected by HOD'


class AttendanceCorrectionRequest(models.Model):
    """
    Formal, audit-logged workflow for requesting post-submission attendance corrections.
    Requires HOD approval before updating records.
    """
    session = models.ForeignKey(
        ClassSession,
        on_delete=models.CASCADE,
        related_name='correction_requests'
    )
    student = models.ForeignKey(
        'academic.StudentProfile',
        on_delete=models.CASCADE,
        related_name='correction_requests'
    )
    record = models.ForeignKey(
        AttendanceRecord,
        on_delete=models.CASCADE,
        related_name='correction_requests'
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='submitted_corrections'
    )
    previous_status = models.CharField(max_length=15, choices=PhysicalAttendance.choices)
    requested_status = models.CharField(max_length=15, choices=PhysicalAttendance.choices)
    reason = models.TextField(help_text="Detailed justification required for attendance correction")
    status = models.CharField(
        max_length=20,
        choices=CorrectionStatus.choices,
        default=CorrectionStatus.PENDING,
        db_index=True
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_corrections'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_comments = models.TextField(blank=True, default="")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Attendance Correction Request'
        verbose_name_plural = 'Attendance Correction Requests'

    def __str__(self):
        return f"Correction [{self.status}]: {self.student.usn} ({self.previous_status} -> {self.requested_status})"


class AttendanceEditLog(models.Model):
    """
    Permanent audit history of every change to an attendance record.
    Preserves previous and new values, reason, actor, and timestamp.
    """
    record = models.ForeignKey(
        AttendanceRecord,
        on_delete=models.CASCADE,
        related_name='edit_logs'
    )
    edited_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True
    )
    previous_physical_status = models.CharField(max_length=15)
    new_physical_status = models.CharField(max_length=15)
    previous_adjustment_status = models.CharField(max_length=25)
    new_adjustment_status = models.CharField(max_length=25)
    reason = models.TextField()
    timestamp = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-timestamp']
        verbose_name = 'Attendance Edit Log'
        verbose_name_plural = 'Attendance Edit Logs'

    def __str__(self):
        actor = self.edited_by.username if self.edited_by else "System"
        return f"[{self.timestamp:%Y-%m-%d %H:%M}] {actor} updated record #{self.record_id}: {self.previous_physical_status}->{self.new_physical_status}"
