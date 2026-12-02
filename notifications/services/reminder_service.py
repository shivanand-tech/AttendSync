from django.utils import timezone
from django.contrib.auth import get_user_model
from django.urls import reverse
from accounts.models import UserRole
from benefits.models import BenefitTicket, TicketStatus
from benefits.services.deadline_service import get_effective_deadline, is_ticket_overdue
from notifications.models import (
    ReminderLog,
    NotificationType,
    NotificationPriority,
)
from notifications.services.notification_service import send_notification

User = get_user_model()


def generate_ticket_reminders(now=None) -> dict:
    """
    Automated reminder generator scanning active benefit tickets.
    Dispatches 48-hour warnings, deadline-day alerts, overdue notices,
    clarification reminders, and reviewer/HOD pending task alerts.
    Strictly prevents duplicate reminders using ReminderLog on a per-day key.
    """
    if now is None:
        now = timezone.now()
    
    today_str = now.date().isoformat()
    dispatched_counts = {
        'warning_48h': 0,
        'deadline_today': 0,
        'overdue': 0,
        'clarification': 0,
        'pending_reviewer': 0,
        'pending_hod': 0,
        'total': 0,
    }

    active_tickets = BenefitTicket.objects.select_related(
        'student', 'student__user', 'student__department', 'assigned_lecturer'
    ).exclude(
        status__in=[TicketStatus.APPROVED, TicketStatus.REJECTED, TicketStatus.DRAFT]
    )

    for ticket in active_tickets:
        student_user = getattr(ticket.student, 'user', None)
        effective_deadline = get_effective_deadline(ticket)

        # -------------------------------------------------------------
        # 1. Deadline Warnings (48h, Today, Overdue)
        # -------------------------------------------------------------
        if effective_deadline and student_user:
            ticket_detail_url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})
            
            if now > effective_deadline:
                # Overdue Alert
                dedup_key = f"OVERDUE_{ticket.ticket_number}_{student_user.id}_{today_str}"
                if not ReminderLog.objects.filter(dedup_key=dedup_key).exists():
                    send_notification(
                        user=student_user,
                        title=f"Ticket Overdue: {ticket.ticket_number}",
                        message=(
                            f"Your benefit application {ticket.ticket_number} is past its statutory "
                            f"submission deadline ({effective_deadline.strftime('%d %b %Y %H:%M')}). "
                            f"Please review your ticket status or request an exceptional review."
                        ),
                        notification_type=NotificationType.TICKET_OVERDUE,
                        priority=NotificationPriority.URGENT,
                        related_model="BenefitTicket",
                        related_id=str(ticket.id),
                        target_url=ticket_detail_url,
                    )
                    ReminderLog.objects.create(
                        dedup_key=dedup_key,
                        user=student_user,
                        reminder_type="OVERDUE",
                        ticket_number=ticket.ticket_number
                    )
                    dispatched_counts['overdue'] += 1
                    dispatched_counts['total'] += 1

            else:
                remaining_hours = (effective_deadline - now).total_seconds() / 3600.0

                if 0 < remaining_hours <= 24:
                    # Deadline Day Alert
                    dedup_key = f"DEADLINE_TODAY_{ticket.ticket_number}_{student_user.id}_{today_str}"
                    if not ReminderLog.objects.filter(dedup_key=dedup_key).exists():
                        send_notification(
                            user=student_user,
                            title=f"Deadline Today: {ticket.ticket_number}",
                            message=(
                                f"Urgent: The deadline for your application {ticket.ticket_number} expires today at "
                                f"{effective_deadline.strftime('%H:%M')}. Ensure all evidence and declarations are complete."
                            ),
                            notification_type=NotificationType.DEADLINE_TODAY,
                            priority=NotificationPriority.URGENT,
                            related_model="BenefitTicket",
                            related_id=str(ticket.id),
                            target_url=ticket_detail_url,
                        )
                        ReminderLog.objects.create(
                            dedup_key=dedup_key,
                            user=student_user,
                            reminder_type="DEADLINE_TODAY",
                            ticket_number=ticket.ticket_number
                        )
                        dispatched_counts['deadline_today'] += 1
                        dispatched_counts['total'] += 1

                elif 24 < remaining_hours <= 48:
                    # 48-Hour Warning Alert
                    dedup_key = f"DEADLINE_48H_{ticket.ticket_number}_{student_user.id}_{today_str}"
                    if not ReminderLog.objects.filter(dedup_key=dedup_key).exists():
                        send_notification(
                            user=student_user,
                            title=f"48-Hour Warning: {ticket.ticket_number}",
                            message=(
                                f"Reminder: Your benefit application {ticket.ticket_number} deadline is in less than "
                                f"48 hours ({effective_deadline.strftime('%d %b %Y %H:%M')})."
                            ),
                            notification_type=NotificationType.DEADLINE_APPROACHING,
                            priority=NotificationPriority.HIGH,
                            related_model="BenefitTicket",
                            related_id=str(ticket.id),
                            target_url=ticket_detail_url,
                        )
                        ReminderLog.objects.create(
                            dedup_key=dedup_key,
                            user=student_user,
                            reminder_type="DEADLINE_48H",
                            ticket_number=ticket.ticket_number
                        )
                        dispatched_counts['warning_48h'] += 1
                        dispatched_counts['total'] += 1

        # -------------------------------------------------------------
        # 2. Clarification Pending Response
        # -------------------------------------------------------------
        if ticket.status == TicketStatus.NEED_CLARIFICATION and student_user:
            dedup_key = f"CLARIFICATION_{ticket.ticket_number}_{student_user.id}_{today_str}"
            if not ReminderLog.objects.filter(dedup_key=dedup_key).exists():
                ticket_detail_url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})
                send_notification(
                    user=student_user,
                    title=f"Clarification Required: {ticket.ticket_number}",
                    message=(
                        f"Action needed: Reviewers requested additional information on ticket {ticket.ticket_number}. "
                        f"Please submit clarification as soon as possible."
                    ),
                    notification_type=NotificationType.CLARIFICATION_REQUESTED,
                    priority=NotificationPriority.HIGH,
                    related_model="BenefitTicket",
                    related_id=str(ticket.id),
                    target_url=ticket_detail_url,
                )
                ReminderLog.objects.create(
                    dedup_key=dedup_key,
                    user=student_user,
                    reminder_type="CLARIFICATION",
                    ticket_number=ticket.ticket_number
                )
                dispatched_counts['clarification'] += 1
                dispatched_counts['total'] += 1

        # -------------------------------------------------------------
        # 3. Pending Reviewer Action (>48h pending with Lecturer)
        # -------------------------------------------------------------
        if ticket.status in [TicketStatus.SUBMITTED, TicketStatus.UNDER_REVIEW, TicketStatus.LECTURER_VERIFICATION]:
            if ticket.assigned_lecturer and ticket.created_at:
                age_hours = (now - ticket.created_at).total_seconds() / 3600.0
                if age_hours > 48:
                    dedup_key = f"PENDING_REV_{ticket.ticket_number}_{ticket.assigned_lecturer.id}_{today_str}"
                    if not ReminderLog.objects.filter(dedup_key=dedup_key).exists():
                        review_url = reverse('benefits:lecturer_ticket_review', kwargs={'ticket_id': ticket.id})
                        send_notification(
                            user=ticket.assigned_lecturer,
                            title=f"Pending Review Reminder: {ticket.ticket_number}",
                            message=(
                                f"Ticket {ticket.ticket_number} (Student {ticket.student.usn}) has been awaiting "
                                f"your recommendation for over 48 hours. Please review."
                            ),
                            notification_type=NotificationType.PENDING_REVIEW,
                            priority=NotificationPriority.HIGH,
                            related_model="BenefitTicket",
                            related_id=str(ticket.id),
                            target_url=review_url,
                        )
                        ReminderLog.objects.create(
                            dedup_key=dedup_key,
                            user=ticket.assigned_lecturer,
                            reminder_type="PENDING_REVIEW",
                            ticket_number=ticket.ticket_number
                        )
                        dispatched_counts['pending_reviewer'] += 1
                        dispatched_counts['total'] += 1

        # -------------------------------------------------------------
        # 4. Pending HOD Approval (>48h in AWAITING_HOD, EXCEPTION_REVIEW, or APPEALED)
        # -------------------------------------------------------------
        if ticket.status in [TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.EXCEPTION_REVIEW, TicketStatus.APPEALED]:
            base_time = ticket.lecturer_reviewed_at or ticket.created_at
            if base_time:
                age_hours = (now - base_time).total_seconds() / 3600.0
                if age_hours > 48:
                    from accounts.permissions import HOD_EQUIVALENT_ROLES
                    hod_users = User.objects.filter(
                        role__in=HOD_EQUIVALENT_ROLES,
                        department=ticket.student.department,
                        is_active=True
                    )
                    review_url = reverse('benefits:hod_ticket_review', kwargs={'ticket_id': ticket.id})
                    for hod in hod_users:
                        dedup_key = f"PENDING_HOD_{ticket.ticket_number}_{hod.id}_{today_str}"
                        if not ReminderLog.objects.filter(dedup_key=dedup_key).exists():
                            send_notification(
                                user=hod,
                                title=f"Pending HOD Approval: {ticket.ticket_number}",
                                message=(
                                    f"Ticket {ticket.ticket_number} ({ticket.get_status_display()}) requires HOD decision "
                                    f"and has been pending for over 48 hours."
                                ),
                                notification_type=NotificationType.PENDING_HOD_APPROVAL,
                                priority=NotificationPriority.HIGH,
                                related_model="BenefitTicket",
                                related_id=str(ticket.id),
                                target_url=review_url,
                            )
                            ReminderLog.objects.create(
                                dedup_key=dedup_key,
                                user=hod,
                                reminder_type="PENDING_HOD",
                                ticket_number=ticket.ticket_number
                            )
                            dispatched_counts['pending_hod'] += 1
                            dispatched_counts['total'] += 1

    return dispatched_counts
