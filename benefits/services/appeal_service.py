from django.utils import timezone
from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from accounts.models import UserRole
from core.services import log_audit
from benefits.models import (
    BenefitTicket,
    TicketAppeal,
    AppealStatus,
    TicketStatus,
    TicketDocument,
    TicketTimeline,
)
from benefits.services.deadline_service import add_working_days
from notifications.models import NotificationType, NotificationPriority
from notifications.services.notification_service import send_notification


def generate_appeal_number() -> str:
    """Generates server-side unique appeal identifier: APL-YYYY-NNNNN."""
    year = timezone.now().year
    prefix = f"APL-{year}-"
    last_appeal = TicketAppeal.objects.filter(
        appeal_number__startswith=prefix
    ).order_by('-appeal_number').first()

    if last_appeal:
        try:
            seq = int(last_appeal.appeal_number.split('-')[-1]) + 1
        except (ValueError, IndexError):
            seq = TicketAppeal.objects.filter(appeal_number__startswith=prefix).count() + 1
    else:
        seq = 1

    candidate = f"{prefix}{seq:05d}"
    while TicketAppeal.objects.filter(appeal_number=candidate).exists():
        seq += 1
        candidate = f"{prefix}{seq:05d}"
    return candidate


def submit_ticket_appeal(
    ticket: BenefitTicket,
    student_user,
    appeal_reason: str,
    uploaded_file=None
) -> TicketAppeal:
    """
    Submits a formal student appeal against a rejected benefit application.
    Enforces statutory appeal deadline (7 working days) and strictly prevents
    unauthorized duplicate appeals.
    """
    if ticket.status != TicketStatus.REJECTED and not ticket.is_appealed:
        raise ValidationError("Only rejected benefit applications can be appealed.")

    if hasattr(ticket, 'appeal_dossier') or ticket.is_appealed:
        raise ValidationError("This ticket has already been appealed once. Duplicate appeals are strictly prohibited.")

    if not appeal_reason or len(appeal_reason.strip()) < 15:
        raise ValidationError("Please provide a thorough justification (minimum 15 characters) for your appeal.")

    dept = ticket.student.department if hasattr(ticket, 'student') and ticket.student else None
    
    # Calculate statutory appeal deadline (7 working days from ticket rejection date or now)
    base_date = (ticket.hod_decided_at or timezone.now()).date()
    appeal_deadline_date = add_working_days(base_date, 7, department=dept)
    tz = timezone.get_current_timezone()
    appeal_deadline_dt = timezone.datetime.combine(
        appeal_deadline_date,
        timezone.datetime.min.time().replace(hour=23, minute=59, second=59),
        tzinfo=tz
    )

    if timezone.now() > appeal_deadline_dt:
        raise ValidationError(f"The statutory appeal window of 7 working days expired on {appeal_deadline_dt.strftime('%d %b %Y')}.")

    with transaction.atomic():
        appeal_number = generate_appeal_number()
        appeal = TicketAppeal.objects.create(
            appeal_number=appeal_number,
            ticket=ticket,
            student=ticket.student,
            appeal_reason=appeal_reason.strip(),
            appeal_deadline=appeal_deadline_dt,
            status=AppealStatus.PENDING,
        )

        ticket.is_appealed = True
        ticket.appeal_reason = appeal_reason.strip()
        ticket.appeal_submitted_at = timezone.now()
        ticket.status = TicketStatus.APPEALED
        ticket.save()

        # Handle optional new evidence upload
        if uploaded_file:
            current_max = ticket.documents.order_by('-version').first()
            next_ver = (current_max.version + 1) if current_max else 2
            TicketDocument.objects.create(
                ticket=ticket,
                document_type='APPEAL_PROOF',
                file=uploaded_file,
                original_filename=getattr(uploaded_file, 'name', 'appeal_doc'),
                file_size=getattr(uploaded_file, 'size', 0),
                version=next_ver,
                description="Formal appeal supporting documentation",
                uploaded_by=student_user
            )

        log_audit(
            action="TICKET_APPEAL_SUBMITTED",
            user=student_user,
            target_model="TicketAppeal",
            target_record_id=str(appeal.id),
            reason=f"Filed appeal {appeal_number} on rejected ticket {ticket.ticket_number}"
        )

        TicketTimeline.objects.create(
            ticket=ticket,
            actor=student_user,
            action="Appeal Submitted",
            previous_status=TicketStatus.REJECTED,
            new_status=TicketStatus.APPEALED,
            notes=f"Appeal {appeal_number} submitted. Reason: {appeal_reason.strip()}"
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
                    title=f"Appeal Submitted: {appeal_number}",
                    message=(
                        f"Student {ticket.student.usn} has submitted formal appeal {appeal_number} "
                        f"for rejected ticket {ticket.ticket_number}. Awaiting HOD adjudication."
                    ),
                    notification_type=NotificationType.APPEAL_SUBMITTED,
                    priority=NotificationPriority.HIGH,
                    related_model="TicketAppeal",
                    related_id=str(appeal.id),
                    target_url=review_url,
                )

    return appeal


def review_ticket_appeal(
    appeal: TicketAppeal,
    reviewer_user,
    decision: str,
    decision_reason: str = ""
) -> TicketAppeal:
    """
    Formally adjudicates a student appeal.
    Authorized HOD or Administrator upholds (approves) or dismisses (rejects) the appeal.
    If upheld, automatically applies attendance adjustments and updates ticket status.
    """
    if appeal.status in [AppealStatus.UPHELD, AppealStatus.DISMISSED]:
        raise ValidationError("This appeal has already received a final adjudication.")

    if decision not in ['UPHELD', 'DISMISSED']:
        raise ValidationError(f"Invalid appeal decision: {decision}. Must be UPHELD or DISMISSED.")

    if not decision_reason or len(decision_reason.strip()) < 10:
        raise ValidationError("Please provide a comprehensive official justification (minimum 10 characters) for the appeal decision.")

    ticket = appeal.ticket

    with transaction.atomic():
        now = timezone.now()
        appeal.decision = decision
        appeal.decision_reason = decision_reason.strip()
        appeal.decided_by = reviewer_user
        appeal.decided_at = now
        appeal.status = AppealStatus.UPHELD if decision == 'UPHELD' else AppealStatus.DISMISSED
        appeal.save()

        ticket.appeal_decision_notes = decision_reason.strip()
        ticket.appeal_decided_at = now

        student_user = getattr(ticket.student, 'user', None)
        ticket_detail_url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})

        if decision == 'UPHELD':
            ticket.status = TicketStatus.APPROVED
            ticket.hod_decision = 'APPROVED'
            ticket.hod_decided_at = now
            ticket.hod_decision_by = reviewer_user
            ticket.hod_decision_reason = f"Approved on appeal {appeal.appeal_number}: {decision_reason.strip()}"
            ticket.save()

            # Apply attendance adjustment if applicable
            from benefits.services.ticket_service import apply_attendance_adjustment
            apply_attendance_adjustment(
                ticket=ticket,
                approving_user=reviewer_user,
                notes=f"Attendance credit approved on Appeal {appeal.appeal_number}"
            )

            log_audit(
                action="APPEAL_UPHELD",
                user=reviewer_user,
                target_model="TicketAppeal",
                target_record_id=str(appeal.id),
                reason=f"HOD upheld appeal {appeal.appeal_number} for {ticket.ticket_number}: {decision_reason}"
            )

            TicketTimeline.objects.create(
                ticket=ticket,
                actor=reviewer_user,
                action="Appeal Upheld (Approved)",
                previous_status=TicketStatus.APPEALED,
                new_status=TicketStatus.APPROVED,
                notes=f"HOD upheld appeal {appeal.appeal_number}. Ticket approved and attendance credited. Reason: {decision_reason}"
            )

            if student_user:
                send_notification(
                    user=student_user,
                    title=f"Appeal Upheld: {ticket.ticket_number}",
                    message=(
                        f"Great news! Your appeal {appeal.appeal_number} for ticket {ticket.ticket_number} "
                        f"was UPHELD. The application has been approved and attendance adjustments applied."
                    ),
                    notification_type=NotificationType.APPEAL_DECIDED,
                    priority=NotificationPriority.NORMAL,
                    related_model="BenefitTicket",
                    related_id=str(ticket.id),
                    target_url=ticket_detail_url,
                )

        else:
            ticket.status = TicketStatus.REJECTED
            ticket.save()

            log_audit(
                action="APPEAL_DISMISSED",
                user=reviewer_user,
                target_model="TicketAppeal",
                target_record_id=str(appeal.id),
                reason=f"HOD dismissed appeal {appeal.appeal_number} for {ticket.ticket_number}: {decision_reason}"
            )

            TicketTimeline.objects.create(
                ticket=ticket,
                actor=reviewer_user,
                action="Appeal Dismissed (Rejected)",
                previous_status=TicketStatus.APPEALED,
                new_status=TicketStatus.REJECTED,
                notes=f"HOD dismissed appeal {appeal.appeal_number}. Ticket remains rejected. Reason: {decision_reason}"
            )

            if student_user:
                send_notification(
                    user=student_user,
                    title=f"Appeal Dismissed: {ticket.ticket_number}",
                    message=(
                        f"Your appeal {appeal.appeal_number} for ticket {ticket.ticket_number} was dismissed: "
                        f"{decision_reason.strip()}"
                    ),
                    notification_type=NotificationType.APPEAL_DECIDED,
                    priority=NotificationPriority.HIGH,
                    related_model="BenefitTicket",
                    related_id=str(ticket.id),
                    target_url=ticket_detail_url,
                )

    return appeal
