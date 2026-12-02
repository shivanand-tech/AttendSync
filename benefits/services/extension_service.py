from django.utils import timezone
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import transaction
from django.urls import reverse
from accounts.models import UserRole
from core.services import log_audit
from benefits.models import (
    BenefitTicket,
    DeadlineExtension,
    ExtensionStatus,
    TicketStatus,
    TicketTimeline,
)
from benefits.services.deadline_service import (
    add_working_days,
    get_effective_deadline,
)
from notifications.models import NotificationType, NotificationPriority
from notifications.services.notification_service import send_notification


def request_deadline_extension(
    ticket: BenefitTicket,
    requestor_user,
    requested_days: int,
    reason: str
) -> DeadlineExtension:
    """
    Submits a formal request for a deadline extension on an active ticket.
    Validates ticket state and prevents duplicate pending requests.
    """
    if ticket.status in [TicketStatus.APPROVED, TicketStatus.REJECTED]:
        raise ValidationError("Cannot request a deadline extension for a finalized ticket.")

    # Guard against duplicate pending requests
    if ticket.deadline_extensions.filter(status=ExtensionStatus.PENDING).exists():
        raise ValidationError("A deadline extension request is already pending review for this ticket.")

    if requested_days < 1 or requested_days > 30:
        raise ValidationError("Requested extension must be between 1 and 30 working days.")

    if not reason or len(reason.strip()) < 10:
        raise ValidationError("Please provide a detailed reason (minimum 10 characters) for the extension request.")

    current_deadline = get_effective_deadline(ticket)
    # Calculate proposed new deadline
    dept = ticket.student.department if hasattr(ticket, 'student') and ticket.student else None
    new_date = add_working_days(current_deadline.date(), requested_days, department=dept)
    tz = timezone.get_current_timezone()
    requested_deadline_dt = timezone.datetime.combine(
        new_date,
        timezone.datetime.min.time().replace(hour=23, minute=59, second=59),
        tzinfo=tz
    )

    extension = DeadlineExtension.objects.create(
        ticket=ticket,
        original_deadline=current_deadline,
        requested_days=requested_days,
        requested_deadline=requested_deadline_dt,
        reason=reason.strip(),
        requestor=requestor_user,
        status=ExtensionStatus.PENDING,
    )

    TicketTimeline.objects.create(
        ticket=ticket,
        actor=requestor_user,
        action="Extension Requested",
        previous_status=ticket.status,
        new_status=ticket.status,
        notes=f"Requested +{requested_days} working days. Reason: {reason.strip()}"
    )

    # Notify Department HOD
    if dept:
        from django.contrib.auth import get_user_model
        User = get_user_model()
        from accounts.permissions import HOD_EQUIVALENT_ROLES
        hods = User.objects.filter(role__in=HOD_EQUIVALENT_ROLES, department=dept, is_active=True)
        review_url = reverse('benefits:hod_ticket_review', kwargs={'ticket_id': ticket.id})
        for hod in hods:
            send_notification(
                user=hod,
                title=f"Extension Requested: {ticket.ticket_number}",
                message=(
                    f"Student {ticket.student.usn} requested a +{requested_days} day deadline extension "
                    f"for ticket {ticket.ticket_number}. Reason: {reason.strip()[:100]}"
                ),
                notification_type=NotificationType.EXTENSION_REQUESTED,
                priority=NotificationPriority.HIGH,
                related_model="DeadlineExtension",
                related_id=str(extension.id),
                target_url=review_url,
            )

    return extension


def review_deadline_extension(
    extension: DeadlineExtension,
    reviewer_user,
    decision: str,
    decision_notes: str = "",
    granted_days: int = None
) -> DeadlineExtension:
    """
    Authorizes or rejects a pending deadline extension request.
    Only authorized HOD or Admin users can execute this review.
    """
    if extension.status != ExtensionStatus.PENDING:
        raise ValidationError("This extension request has already been reviewed.")

    if decision not in [ExtensionStatus.APPROVED, ExtensionStatus.REJECTED]:
        raise ValidationError(f"Invalid extension decision: {decision}")

    ticket = extension.ticket
    dept = ticket.student.department if hasattr(ticket, 'student') and ticket.student else None

    with transaction.atomic():
        now = timezone.now()
        extension.reviewed_by = reviewer_user
        extension.reviewed_at = now
        extension.decision_notes = decision_notes.strip()

        if decision == ExtensionStatus.APPROVED:
            days = granted_days or extension.requested_days
            new_date = add_working_days(extension.original_deadline.date(), days, department=dept)
            tz = timezone.get_current_timezone()
            extended_dt = timezone.datetime.combine(
                new_date,
                timezone.datetime.min.time().replace(hour=23, minute=59, second=59),
                tzinfo=tz
            )
            extension.extended_deadline = extended_dt
            extension.status = ExtensionStatus.APPROVED
            extension.save()

            # Audit record
            log_audit(
                action="DEADLINE_EXTENSION_APPROVED",
                user=reviewer_user,
                target_model="DeadlineExtension",
                target_record_id=str(extension.id),
                reason=f"Approved +{days} days for {ticket.ticket_number}. New deadline: {extended_dt.isoformat()}"
            )

            TicketTimeline.objects.create(
                ticket=ticket,
                actor=reviewer_user,
                action="Extension Approved",
                previous_status=ticket.status,
                new_status=ticket.status,
                notes=f"HOD approved deadline extension to {extended_dt.strftime('%d %b %Y %H:%M')} (+{days} days). Notes: {decision_notes}"
            )

            # Notify student of updated deadline
            student_user = getattr(ticket.student, 'user', None)
            if student_user:
                ticket_detail_url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})
                send_notification(
                    user=student_user,
                    title=f"Deadline Extended: {ticket.ticket_number}",
                    message=(
                        f"Good news! Your deadline extension request for ticket {ticket.ticket_number} "
                        f"was approved. Your updated submission deadline is now {extended_dt.strftime('%d %b %Y %H:%M')}."
                    ),
                    notification_type=NotificationType.EXTENSION_GRANTED,
                    priority=NotificationPriority.NORMAL,
                    related_model="BenefitTicket",
                    related_id=str(ticket.id),
                    target_url=ticket_detail_url,
                )

        else:
            extension.status = ExtensionStatus.REJECTED
            extension.save()

            log_audit(
                action="DEADLINE_EXTENSION_REJECTED",
                user=reviewer_user,
                target_model="DeadlineExtension",
                target_record_id=str(extension.id),
                reason=f"Rejected extension for {ticket.ticket_number}: {decision_notes}"
            )

            TicketTimeline.objects.create(
                ticket=ticket,
                actor=reviewer_user,
                action="Extension Rejected",
                previous_status=ticket.status,
                new_status=ticket.status,
                notes=f"HOD declined extension request. Notes: {decision_notes}"
            )

            student_user = getattr(ticket.student, 'user', None)
            if student_user:
                ticket_detail_url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})
                send_notification(
                    user=student_user,
                    title=f"Extension Declined: {ticket.ticket_number}",
                    message=(
                        f"Your deadline extension request for ticket {ticket.ticket_number} was not approved. "
                        f"Reason: {decision_notes or 'Standard college deadline policy applies.'}"
                    ),
                    notification_type=NotificationType.EXTENSION_REJECTED,
                    priority=NotificationPriority.HIGH,
                    related_model="BenefitTicket",
                    related_id=str(ticket.id),
                    target_url=ticket_detail_url,
                )

    return extension
