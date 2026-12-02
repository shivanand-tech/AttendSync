from django.utils import timezone
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from accounts.models import UserRole
from core.services import log_audit
from benefits.models import (
    BenefitTicket,
    MedicalExceptionCase,
    MedicalExceptionCategory,
    ExceptionDecision,
    TicketStatus,
    TicketPriority,
    TicketTimeline,
)
from notifications.models import NotificationType, NotificationPriority
from notifications.services.notification_service import send_notification


def create_or_route_medical_exception(
    ticket: BenefitTicket,
    exception_category: str,
    explanation: str,
    hospital_name: str = "",
    admission_date=None,
    discharge_date=None
) -> MedicalExceptionCase:
    """
    Routes an emergency, serious illness, or delayed medical claim into the
    formal exception review queue.
    Crucial Rule: Serious medical cases are NEVER auto-rejected on deadline alone!
    """
    if admission_date and discharge_date and admission_date > discharge_date:
        raise ValidationError("Hospital admission date cannot be after discharge date.")

    if not explanation or len(explanation.strip()) < 10:
        raise ValidationError("Please provide a comprehensive explanation (at least 10 characters) for exceptional review.")

    with transaction.atomic():
        # Set elevated priority based on emergency severity
        if exception_category in [MedicalExceptionCategory.HOSPITALIZATION, MedicalExceptionCategory.EMERGENCY_TREATMENT]:
            ticket.priority = TicketPriority.URGENT
        else:
            ticket.priority = TicketPriority.HIGH

        ticket.exception_requested = True
        ticket.is_late_submission = True
        ticket.late_submission_reason = explanation.strip()
        ticket.status = TicketStatus.EXCEPTION_REVIEW
        ticket.save()

        exception_case, created = MedicalExceptionCase.objects.update_or_create(
            ticket=ticket,
            defaults={
                'exception_category': exception_category,
                'hospital_clinic_name': hospital_name.strip(),
                'admission_date': admission_date,
                'discharge_date': discharge_date,
                'explanation': explanation.strip(),
                'decision': ExceptionDecision.PENDING,
            }
        )

        TicketTimeline.objects.create(
            ticket=ticket,
            actor=ticket.student.user if hasattr(ticket.student, 'user') else None,
            action="Medical Exception Routed",
            previous_status=TicketStatus.SUBMITTED,
            new_status=TicketStatus.EXCEPTION_REVIEW,
            notes=f"Exceptional Review Category: {exception_case.get_exception_category_display()}. Reason: {explanation.strip()}"
        )

        # Notify Department HOD
        dept = ticket.student.department if hasattr(ticket, 'student') and ticket.student else None
        if dept:
            from django.contrib.auth import get_user_model
            User = get_user_model()
            from accounts.permissions import HOD_EQUIVALENT_ROLES
            hods = User.objects.filter(role__in=HOD_EQUIVALENT_ROLES, department=dept, is_active=True)
            review_url = reverse('benefits:hod_ticket_review', kwargs={'ticket_id': ticket.id})
            for hod in hods:
                send_notification(
                    user=hod,
                    title=f"Exception Review Required: {ticket.ticket_number}",
                    message=(
                        f"Student {ticket.student.usn} submitted an emergency/late medical claim "
                        f"under {exception_case.get_exception_category_display()}. Requires HOD exception adjudication."
                    ),
                    notification_type=NotificationType.EXCEPTION_SUBMITTED,
                    priority=NotificationPriority.URGENT,
                    related_model="MedicalExceptionCase",
                    related_id=str(exception_case.id),
                    target_url=review_url,
                )

    return exception_case


def review_medical_exception(
    exception_case: MedicalExceptionCase,
    reviewer_user,
    decision: str,
    decision_notes: str = ""
) -> MedicalExceptionCase:
    """
    Adjudicates a pending medical exception case.
    Authorized HOD or Administrator evaluates validity and compassionate grounds.
    """
    if exception_case.decision != ExceptionDecision.PENDING:
        raise ValidationError("This exception case has already been adjudicated.")

    if decision not in [ExceptionDecision.GRANTED, ExceptionDecision.DENIED]:
        raise ValidationError(f"Invalid exception decision: {decision}")

    ticket = exception_case.ticket

    with transaction.atomic():
        now = timezone.now()
        exception_case.reviewed_by = reviewer_user
        exception_case.reviewed_at = now
        exception_case.decision = decision
        exception_case.decision_notes = decision_notes.strip()
        exception_case.save()

        ticket.exception_decision_notes = decision_notes.strip()

        if decision == ExceptionDecision.GRANTED:
            ticket.exception_granted = True
            # Transition to Lecturer verification or Awaiting HOD
            if ticket.assigned_lecturer:
                ticket.status = TicketStatus.LECTURER_VERIFICATION
            else:
                ticket.status = TicketStatus.AWAITING_HOD_APPROVAL
            ticket.save()

            log_audit(
                action="MEDICAL_EXCEPTION_GRANTED",
                user=reviewer_user,
                target_model="MedicalExceptionCase",
                target_record_id=str(exception_case.id),
                reason=f"Granted exception for {ticket.ticket_number} ({exception_case.get_exception_category_display()}): {decision_notes}"
            )

            TicketTimeline.objects.create(
                ticket=ticket,
                actor=reviewer_user,
                action="Medical Exception Granted",
                previous_status=TicketStatus.EXCEPTION_REVIEW,
                new_status=ticket.status,
                notes=f"Exception granted by HOD on compassionate/medical grounds. Progressing to standard verification. Notes: {decision_notes}"
            )

            student_user = getattr(ticket.student, 'user', None)
            if student_user:
                ticket_detail_url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})
                send_notification(
                    user=student_user,
                    title=f"Exception Request Granted: {ticket.ticket_number}",
                    message=(
                        f"Your late/emergency medical exception for ticket {ticket.ticket_number} was granted "
                        f"by the HOD. Your application has proceeded to active verification."
                    ),
                    notification_type=NotificationType.EXCEPTION_DECIDED,
                    priority=NotificationPriority.NORMAL,
                    related_model="BenefitTicket",
                    related_id=str(ticket.id),
                    target_url=ticket_detail_url,
                )

        else:
            ticket.exception_granted = False
            ticket.status = TicketStatus.REJECTED
            ticket.save()

            log_audit(
                action="MEDICAL_EXCEPTION_DENIED",
                user=reviewer_user,
                target_model="MedicalExceptionCase",
                target_record_id=str(exception_case.id),
                reason=f"Denied exception for {ticket.ticket_number}: {decision_notes}"
            )

            TicketTimeline.objects.create(
                ticket=ticket,
                actor=reviewer_user,
                action="Medical Exception Denied",
                previous_status=TicketStatus.EXCEPTION_REVIEW,
                new_status=TicketStatus.REJECTED,
                notes=f"Exception denied by HOD. Notes: {decision_notes}"
            )

            student_user = getattr(ticket.student, 'user', None)
            if student_user:
                ticket_detail_url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})
                send_notification(
                    user=student_user,
                    title=f"Exception Request Denied: {ticket.ticket_number}",
                    message=(
                        f"Your exception request for ticket {ticket.ticket_number} was denied: "
                        f"{decision_notes or 'Does not meet institutional emergency exception criteria.'}"
                    ),
                    notification_type=NotificationType.EXCEPTION_DECIDED,
                    priority=NotificationPriority.HIGH,
                    related_model="BenefitTicket",
                    related_id=str(ticket.id),
                    target_url=ticket_detail_url,
                )

    return exception_case
