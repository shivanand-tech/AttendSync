import uuid
from django.db import models
from django.conf import settings
from django.utils import timezone


class NotificationPriority(models.TextChoices):
    LOW = 'LOW', 'Low'
    NORMAL = 'NORMAL', 'Normal'
    HIGH = 'HIGH', 'High'
    URGENT = 'URGENT', 'Urgent'


class NotificationType(models.TextChoices):
    GENERAL = 'GENERAL', 'General System Notification'
    DEADLINE_APPROACHING = 'DEADLINE_APPROACHING', 'Deadline Approaching (48-Hour Warning)'
    DEADLINE_TODAY = 'DEADLINE_TODAY', 'Deadline Expiring Today'
    TICKET_OVERDUE = 'TICKET_OVERDUE', 'Ticket Past Deadline / Overdue'
    CLARIFICATION_REQUESTED = 'CLARIFICATION_REQUESTED', 'Clarification Requested by Reviewer'
    CLARIFICATION_SUBMITTED = 'CLARIFICATION_SUBMITTED', 'Clarification Submitted by Student'
    PENDING_REVIEW = 'PENDING_REVIEW', 'Pending Reviewer Action'
    PENDING_HOD_APPROVAL = 'PENDING_HOD_APPROVAL', 'Pending HOD Approval'
    TICKET_APPROVED = 'TICKET_APPROVED', 'Benefit Ticket Approved'
    TICKET_REJECTED = 'TICKET_REJECTED', 'Benefit Ticket Rejected'
    EXTENSION_REQUESTED = 'EXTENSION_REQUESTED', 'Deadline Extension Requested'
    EXTENSION_GRANTED = 'EXTENSION_GRANTED', 'Deadline Extension Granted'
    EXTENSION_REJECTED = 'EXTENSION_REJECTED', 'Deadline Extension Rejected'
    EXCEPTION_SUBMITTED = 'EXCEPTION_SUBMITTED', 'Medical Exception Case Submitted'
    EXCEPTION_DECIDED = 'EXCEPTION_DECIDED', 'Medical Exception Case Decided'
    APPEAL_SUBMITTED = 'APPEAL_SUBMITTED', 'Appeal Submitted'
    APPEAL_DECIDED = 'APPEAL_DECIDED', 'Appeal Decided'


class Notification(models.Model):
    """
    Core notification model delivering in-app alerts, deadline warnings,
    and workflow milestones with priority, direct target navigation, and read state.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notifications'
    )
    title = models.CharField(max_length=255)
    message = models.TextField()
    notification_type = models.CharField(
        max_length=50,
        choices=NotificationType.choices,
        default=NotificationType.GENERAL,
        db_index=True
    )
    priority = models.CharField(
        max_length=20,
        choices=NotificationPriority.choices,
        default=NotificationPriority.NORMAL,
        db_index=True
    )
    related_model = models.CharField(max_length=100, blank=True, help_text="e.g. BenefitTicket, TicketAppeal")
    related_id = models.CharField(max_length=100, blank=True, help_text="UUID or PK of related object")
    target_url = models.CharField(max_length=500, blank=True, help_text="Direct redirect URL when clicked")
    is_read = models.BooleanField(default=False, db_index=True)
    read_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['user', 'is_read', '-created_at']),
            models.Index(fields=['notification_type']),
        ]

    def __str__(self):
        return f"[{self.get_priority_display()}] {self.user.username}: {self.title}"

    def mark_as_read(self):
        if not self.is_read:
            self.is_read = True
            self.read_at = timezone.now()
            self.save(update_fields=['is_read', 'read_at'])


class NotificationPreference(models.Model):
    """
    User-configurable delivery preferences.
    In-app notifications remain the guaranteed system default.
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notification_preferences'
    )
    email_notifications_enabled = models.BooleanField(
        default=True,
        help_text="Receive transactional email alerts for critical milestones"
    )
    deadline_reminders_enabled = models.BooleanField(
        default=True,
        help_text="Receive advance deadline reminders (48-hour & deadline day)"
    )
    review_alerts_enabled = models.BooleanField(
        default=True,
        help_text="Staff: receive reminders for pending reviews & approvals"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Preferences for {self.user.username}"


class DeliveryChannel(models.TextChoices):
    IN_APP = 'IN_APP', 'In-App Portal Notification'
    EMAIL = 'EMAIL', 'Institutional Transactional Email'


class DeliveryStatus(models.TextChoices):
    DELIVERED = 'DELIVERED', 'Successfully Delivered'
    FAILED = 'FAILED', 'Delivery Failed'
    SKIPPED = 'SKIPPED', 'Skipped (Preferences Disabled or Dummy Email)'


class NotificationDeliveryLog(models.Model):
    """
    Immutable audit history of all notification transmissions.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    notification = models.ForeignKey(
        Notification,
        on_delete=models.CASCADE,
        related_name='delivery_logs'
    )
    channel = models.CharField(
        max_length=20,
        choices=DeliveryChannel.choices,
        default=DeliveryChannel.IN_APP
    )
    recipient_email = models.CharField(max_length=255, blank=True)
    status = models.CharField(
        max_length=20,
        choices=DeliveryStatus.choices,
        default=DeliveryStatus.DELIVERED
    )
    error_message = models.TextField(blank=True)
    dispatched_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-dispatched_at']

    def __str__(self):
        return f"{self.channel} -> {self.notification.user.username} [{self.status}]"


class ReminderLog(models.Model):
    """
    Deduplication registry ensuring no user receives redundant duplicate reminders
    for the same ticket and milestone on the same calendar day.
    """
    dedup_key = models.CharField(max_length=255, unique=True, db_index=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='reminder_logs'
    )
    reminder_type = models.CharField(max_length=50)
    ticket_number = models.CharField(max_length=50, blank=True)
    dispatched_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-dispatched_at']

    def __str__(self):
        return f"ReminderLog: {self.dedup_key}"
