import uuid
from django.db import models
from django.utils.translation import gettext_lazy as _
from accounts.models import User
from core.models import Department


class ReportType(models.TextChoices):
    STUDENT_ATTENDANCE = 'STUDENT_ATTENDANCE', _('Student Attendance Report')
    SUBJECT_ATTENDANCE = 'SUBJECT_ATTENDANCE', _('Subject Attendance Report')
    SEMESTER_ATTENDANCE = 'SEMESTER_ATTENDANCE', _('Semester Attendance Report')
    SECTION_ATTENDANCE = 'SECTION_ATTENDANCE', _('Section Attendance Report')
    DEPARTMENT_ATTENDANCE = 'DEPARTMENT_ATTENDANCE', _('Department Attendance Report')
    LOW_ATTENDANCE = 'LOW_ATTENDANCE', _('Low Attendance Critical Report')
    BENEFIT_APPLICATIONS = 'BENEFIT_APPLICATIONS', _('Benefit Applications Report')
    EVENT_PARTICIPATION = 'EVENT_PARTICIPATION', _('Event Participation Report')
    MEDICAL_APPLICATION_STATUS = 'MEDICAL_APPLICATION_STATUS', _('Medical Application Status Report')
    APPROVAL_HISTORY = 'APPROVAL_HISTORY', _('Approval History Report')
    TICKET_DEADLINE = 'TICKET_DEADLINE', _('Ticket Deadline Performance Report')
    AUDIT_REPORT = 'AUDIT_REPORT', _('System & Integrity Audit Report')


class ReportFormat(models.TextChoices):
    PDF = 'PDF', _('PDF Document')
    EXCEL = 'EXCEL', _('Excel Spreadsheet (XLSX)')
    CSV = 'CSV', _('Comma Separated Values (CSV)')


class ReportLog(models.Model):
    """
    Append-only, tamper-evident audit record of generated and exported institutional reports.
    Tracks report type, recipient, requesting parameters, row count, and IP.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    report_type = models.CharField(max_length=40, choices=ReportType.choices)
    report_format = models.CharField(max_length=10, choices=ReportFormat.choices)
    generated_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, null=True, related_name='generated_reports'
    )
    department = models.ForeignKey(
        Department, on_delete=models.SET_NULL, null=True, blank=True
    )
    parameters = models.JSONField(default=dict, blank=True)
    row_count = models.PositiveIntegerField(default=0)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    generated_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-generated_at']
        verbose_name = _('Report Audit Log')
        verbose_name_plural = _('Report Audit Logs')

    def __str__(self):
        user_label = self.generated_by.username if self.generated_by else 'System'
        return f"{self.report_type} ({self.report_format}) by {user_label} at {self.generated_at:%Y-%m-%d %H:%M}"

    def save(self, *args, **kwargs):
        if not self._state.adding:
            raise ValueError("ReportLog records are immutable and cannot be updated.")
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        raise ValueError("ReportLog records are immutable and cannot be deleted.")
