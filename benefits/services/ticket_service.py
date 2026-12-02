import datetime
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.contrib.auth import get_user_model
from accounts.models import UserRole
from accounts.permissions import HOD_EQUIVALENT_ROLES
from benefits.models import (
    BenefitCategory,
    BenefitCategoryType,
    DeadlineRuleType,
    BenefitTicket,
    TicketStatus,
    TicketPriority,
    TicketDocument,
    TicketTimeline,
    AttendanceAdjustment,
    TicketNotification,
)
from attendance.models import (
    ClassSession, AttendanceRecord, SessionStatus,
    PhysicalAttendance, AdjustmentStatus
)

User = get_user_model()


from benefits.services.deadline_service import (
    calculate_category_deadline,
    add_working_days as deadline_add_working_days,
    is_working_day,
)


def add_working_days(start_date: datetime.date, num_days: int) -> datetime.date:
    """Delegates to centralized deadline engine respecting holidays."""
    return deadline_add_working_days(start_date, num_days)


def calculate_deadline(category: BenefitCategory, start_date: datetime.date, end_date: datetime.date, submission_date: datetime.date = None) -> datetime.datetime:
    """Delegates to centralized deadline engine respecting working days and holiday calendar."""
    return calculate_category_deadline(category, start_date, end_date)



def generate_ticket_number() -> str:
    """
    Generates server-side unique ticket number: ATD-YYYY-NNNNN.
    Uses database row counting and atomic query to guarantee uniqueness.
    """
    year = timezone.now().year
    prefix = f"ATD-{year}-"
    
    last_ticket = BenefitTicket.objects.filter(
        ticket_number__startswith=prefix
    ).order_by('-ticket_number').first()

    if last_ticket:
        try:
            last_seq = int(last_ticket.ticket_number.split('-')[-1])
            seq = last_seq + 1
        except (ValueError, IndexError):
            seq = BenefitTicket.objects.filter(ticket_number__startswith=prefix).count() + 1
    else:
        seq = 1

    candidate = f"{prefix}{seq:05d}"
    # Guard against rare race condition
    while BenefitTicket.objects.filter(ticket_number=candidate).exists():
        seq += 1
        candidate = f"{prefix}{seq:05d}"

    return candidate


def notify_user(recipient, ticket, notification_type, title, message):
    """Creates in-app notification for user and triggers central notifications."""
    if recipient:
        TicketNotification.objects.create(
            recipient=recipient,
            ticket=ticket,
            notification_type=notification_type,
            title=title,
            message=message
        )
        try:
            from django.urls import reverse
            from notifications.services.notification_service import send_notification
            target_url = reverse('benefits:ticket_detail', kwargs={'ticket_id': ticket.id})
            send_notification(
                user=recipient,
                title=title,
                message=message,
                notification_type=notification_type,
                related_model="BenefitTicket",
                related_id=str(ticket.id),
                target_url=target_url,
            )
        except Exception:
            pass



@transaction.atomic
def create_benefit_ticket(
    student,
    category,
    title,
    description,
    start_date,
    end_date,
    organization_or_institution="",
    periods_affected="",
    affected_subjects=None,
    student_comments="",
    declaration_confirmed=False,
    uploaded_file=None,
    document_type='OTHER',
    late_submission_reason="",
    is_late=False,
    linked_event=None,
    linked_participant=None,
    actor=None,
) -> BenefitTicket:
    """
    Validates submission and creates new BenefitTicket with initial documents,
    computed deadline, exception flags, event linkage, and timeline audit log.
    """
    if not declaration_confirmed:
        raise ValidationError("You must acknowledge and confirm the accuracy declaration.")

    if start_date > end_date:
        raise ValidationError("End date cannot be earlier than start date.")

    now = timezone.now()
    deadline = calculate_deadline(category, start_date, end_date, submission_date=now.date())

    is_actually_late = (now > deadline) or is_late
    exception_requested = False
    
    # Initial status determination
    if is_actually_late:
        if not category.allow_late_submission_with_exception:
            raise ValidationError(f"The deadline for this category was {deadline.strftime('%Y-%m-%d')}. Late submissions are not accepted.")
        if not late_submission_reason.strip():
            raise ValidationError("This submission is past the deadline. An explanatory reason is mandatory for exception review.")
        exception_requested = True
        status = TicketStatus.EXCEPTION_REVIEW
        priority = TicketPriority.HIGH
    else:
        # Normal workflow
        if category.requires_lecturer_verification:
            status = TicketStatus.LECTURER_VERIFICATION
        else:
            status = TicketStatus.AWAITING_HOD_APPROVAL
        priority = TicketPriority.NORMAL

    # High priority for emergencies
    if category.category_type in [BenefitCategoryType.HOSPITALIZATION, BenefitCategoryType.MEDICAL]:
        if (end_date - start_date).days >= 3:
            priority = TicketPriority.URGENT

    ticket_number = generate_ticket_number()

    # Event & Participant Linkage (Phase 5)
    matched_participant = linked_participant
    if linked_event and not matched_participant:
        from events.models import EventParticipant
        matched_participant = EventParticipant.objects.filter(
            event=linked_event,
            usn__iexact=student.usn
        ).first()

    is_coord_verified = False
    coord_verified_by = None
    coord_verified_at = None
    coord_comments = ""

    if matched_participant and matched_participant.verification_status == 'VERIFIED':
        is_coord_verified = True
        coord_verified_by = matched_participant.verified_by
        coord_verified_at = matched_participant.verified_at or timezone.now()
        coord_comments = f"Verified via official event roster ({matched_participant.event.code})."

    ticket = BenefitTicket.objects.create(
        ticket_number=ticket_number,
        student=student,
        category=category,
        title=title,
        organization_or_institution=organization_or_institution,
        description=description,
        start_date=start_date,
        end_date=end_date,
        periods_affected=periods_affected,
        student_comments=student_comments,
        declaration_confirmed=declaration_confirmed,
        priority=priority,
        status=status,
        calculated_deadline=deadline,
        is_late_submission=is_actually_late,
        exception_requested=exception_requested,
        late_submission_reason=late_submission_reason if is_actually_late else "",
        linked_event=linked_event,
        linked_participant=matched_participant,
        is_coordinator_verified=is_coord_verified,
        coordinator_verified_by=coord_verified_by,
        coordinator_verified_at=coord_verified_at,
        coordinator_comments=coord_comments,
    )

    if affected_subjects:
        ticket.affected_subjects.set(affected_subjects)

    # Auto-initialize medical exception case if emergency or late medical claim
    if exception_requested and category.category_type in [BenefitCategoryType.MEDICAL, BenefitCategoryType.HOSPITALIZATION]:
        from benefits.models import MedicalExceptionCase, MedicalExceptionCategory, ExceptionDecision
        exc_cat = MedicalExceptionCategory.HOSPITALIZATION if category.category_type == BenefitCategoryType.HOSPITALIZATION else MedicalExceptionCategory.SERIOUS_ILLNESS
        MedicalExceptionCase.objects.get_or_create(
            ticket=ticket,
            defaults={
                'exception_category': exc_cat,
                'explanation': late_submission_reason or "Late emergency submission",
                'decision': ExceptionDecision.PENDING,
            }
        )

    # Save document if uploaded
    if uploaded_file:
        TicketDocument.objects.create(
            ticket=ticket,
            document_type=document_type,
            file=uploaded_file,
            original_filename=getattr(uploaded_file, 'name', 'document'),
            file_size=getattr(uploaded_file, 'size', 0),
            version=1,
            description="Initial application supporting proof",
            uploaded_by=actor
        )
    elif category.requires_document_upload and not is_coord_verified:
        raise ValidationError(f"Supporting documentation is required for category '{category.name}'.")

    # Audit timeline
    notes_str = f"Submitted by {student.usn}. Category: {category.name}. Deadline: {deadline.strftime('%Y-%m-%d %H:%M')}."
    if linked_event:
        notes_str += f" Linked Event: {linked_event.code}."
    if is_coord_verified:
        notes_str += " Event participation pre-verified on coordinator roster."

    TicketTimeline.objects.create(
        ticket=ticket,
        actor=actor,
        action="Application Created & Submitted",
        previous_status="",
        new_status=status,
        notes=notes_str
    )

    # In-app notification for student
    notify_user(
        recipient=student.user,
        ticket=ticket,
        notification_type='SUBMITTED',
        title=f"Application {ticket.ticket_number} Received",
        message=f"Your {category.name} application for {start_date} to {end_date} has been submitted. Status: {ticket.get_status_display()}."
    )

    # In-app notification for Department HOD
    hod_users = User.objects.filter(
        role__in=HOD_EQUIVALENT_ROLES,
        department=student.department,
        is_active=True
    )
    for hod in hod_users:
        notify_user(
            recipient=hod,
            ticket=ticket,
            notification_type='SUBMITTED',
            title=f"New Benefit Application: {ticket.ticket_number}",
            message=f"Student {student.usn} submitted {category.name} ({ticket.title}). Status: {ticket.get_status_display()}."
        )

    return ticket


@transaction.atomic
def transition_ticket_status(ticket: BenefitTicket, new_status: str, actor, notes: str = "", metadata: dict = None) -> BenefitTicket:
    """
    Enforces valid state machine transitions and logs append-only audit trail.
    """
    old_status = ticket.status

    VALID_TRANSITIONS = {
        TicketStatus.DRAFT: [TicketStatus.SUBMITTED],
        TicketStatus.SUBMITTED: [TicketStatus.UNDER_REVIEW, TicketStatus.LECTURER_VERIFICATION, TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.EXCEPTION_REVIEW, TicketStatus.REJECTED],
        TicketStatus.LECTURER_VERIFICATION: [TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.NEED_CLARIFICATION, TicketStatus.REJECTED, TicketStatus.UNDER_REVIEW],
        TicketStatus.COORDINATOR_VERIFICATION: [TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.NEED_CLARIFICATION, TicketStatus.REJECTED],
        TicketStatus.EXCEPTION_REVIEW: [TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.APPROVED, TicketStatus.REJECTED, TicketStatus.NEED_CLARIFICATION],
        TicketStatus.AWAITING_HOD_APPROVAL: [TicketStatus.APPROVED, TicketStatus.REJECTED, TicketStatus.NEED_CLARIFICATION, TicketStatus.EXCEPTION_REVIEW],
        TicketStatus.UNDER_REVIEW: [TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.LECTURER_VERIFICATION, TicketStatus.NEED_CLARIFICATION, TicketStatus.REJECTED, TicketStatus.APPROVED],
        TicketStatus.NEED_CLARIFICATION: [TicketStatus.UNDER_REVIEW, TicketStatus.LECTURER_VERIFICATION, TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.REJECTED],
        TicketStatus.APPROVED: [TicketStatus.ATTENDANCE_UPDATE_PENDING, TicketStatus.ATTENDANCE_UPDATED, TicketStatus.CLOSED],
        TicketStatus.ATTENDANCE_UPDATE_PENDING: [TicketStatus.ATTENDANCE_UPDATED],
        TicketStatus.ATTENDANCE_UPDATED: [TicketStatus.CLOSED],
        TicketStatus.REJECTED: [TicketStatus.APPEALED, TicketStatus.CLOSED],
        TicketStatus.APPEALED: [TicketStatus.UNDER_REVIEW, TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.APPROVED, TicketStatus.REJECTED],
        TicketStatus.CLOSED: [],
    }

    allowed = VALID_TRANSITIONS.get(old_status, [])
    if new_status not in allowed:
        raise ValidationError(f"Illegal state transition from {old_status} to {new_status}.")

    ticket.status = new_status
    ticket.save()

    TicketTimeline.objects.create(
        ticket=ticket,
        actor=actor,
        action=f"Status changed to {ticket.get_status_display()}",
        previous_status=old_status,
        new_status=new_status,
        notes=notes
    )

    return ticket


@transaction.atomic
def process_coordinator_verification(ticket: BenefitTicket, coordinator, is_verified: bool, comments: str) -> BenefitTicket:
    """
    Event coordinator certification step (Phase 5).
    Certifies student's official participation on institutional event roster.
    """
    ticket.is_coordinator_verified = is_verified
    ticket.coordinator_verified_by = coordinator
    ticket.coordinator_verified_at = timezone.now()
    ticket.coordinator_comments = comments

    action_text = "Coordinator Certified Participation" if is_verified else "Coordinator Flagged Discrepancy"

    TicketTimeline.objects.create(
        ticket=ticket,
        actor=coordinator,
        action=f"Event Coordinator Check: {action_text}",
        previous_status=ticket.status,
        new_status=ticket.status,
        notes=comments or ("Participation certified against event roster." if is_verified else "Participation could not be verified on official roster.")
    )

    ticket.save()
    return ticket


@transaction.atomic
def process_lecturer_review(ticket: BenefitTicket, lecturer, recommendation: str, comments: str) -> BenefitTicket:
    """
    Lecturer verification step:
    - recommendation: 'RECOMMENDED', 'NOT_RECOMMENDED', 'NEEDS_INFO'
    """
    if ticket.status not in [TicketStatus.LECTURER_VERIFICATION, TicketStatus.UNDER_REVIEW]:
        raise ValidationError(f"Ticket {ticket.ticket_number} is not pending lecturer verification.")

    ticket.lecturer_recommendation = recommendation
    ticket.lecturer_comments = comments
    ticket.lecturer_reviewed_at = timezone.now()
    ticket.lecturer_reviewer = lecturer

    if recommendation == 'RECOMMENDED':
        next_status = TicketStatus.AWAITING_HOD_APPROVAL
        action_note = f"Lecturer {lecturer.get_full_name()} recommended approval: {comments}"
    elif recommendation == 'NOT_RECOMMENDED':
        next_status = TicketStatus.AWAITING_HOD_APPROVAL  # HOD still makes final decision
        action_note = f"Lecturer {lecturer.get_full_name()} did not recommend approval: {comments}"
    elif recommendation == 'NEEDS_INFO':
        next_status = TicketStatus.NEED_CLARIFICATION
        ticket.clarification_requested_notes = comments
        action_note = f"Lecturer requested clarification: {comments}"
        notify_user(
            recipient=ticket.student.user,
            ticket=ticket,
            notification_type='CLARIFICATION_REQUESTED',
            title=f"Clarification Requested on {ticket.ticket_number}",
            message=f"Lecturer {lecturer.get_full_name()} requested clarification: {comments}"
        )
    else:
        raise ValidationError("Invalid lecturer recommendation.")

    ticket.status = next_status
    ticket.save()

    TicketTimeline.objects.create(
        ticket=ticket,
        actor=lecturer,
        action=f"Lecturer Review: {recommendation}",
        previous_status=TicketStatus.LECTURER_VERIFICATION,
        new_status=next_status,
        notes=action_note
    )

    return ticket


@transaction.atomic
def process_hod_decision(ticket: BenefitTicket, hod, decision: str, reason: str, grant_exception: bool = False) -> BenefitTicket:
    """
    HOD final decision:
    - decision: 'APPROVED', 'REJECTED', 'EXCEPTION_APPROVED', 'CLARIFICATION_REQUIRED'
    If APPROVED/EXCEPTION_APPROVED: immediately invokes apply_attendance_adjustment.
    """
    if ticket.status not in [TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.EXCEPTION_REVIEW, TicketStatus.UNDER_REVIEW]:
        raise ValidationError(f"Ticket {ticket.ticket_number} is not in a valid state for HOD decision.")

    ticket.hod_decision = decision
    ticket.hod_decision_reason = reason
    ticket.hod_decided_at = timezone.now()
    ticket.hod_decision_by = hod

    if grant_exception or decision == 'EXCEPTION_APPROVED':
        ticket.exception_granted = True
        ticket.exception_decision_notes = reason

    if decision in ['APPROVED', 'EXCEPTION_APPROVED']:
        ticket.status = TicketStatus.APPROVED
        ticket.save()

        TicketTimeline.objects.create(
            ticket=ticket,
            actor=hod,
            action=f"HOD Decision: {decision}",
            previous_status=TicketStatus.AWAITING_HOD_APPROVAL,
            new_status=TicketStatus.APPROVED,
            notes=f"Approved by HOD {hod.get_full_name()}. Reason: {reason}"
        )

        notify_user(
            recipient=ticket.student.user,
            ticket=ticket,
            notification_type='APPROVED',
            title=f"Application {ticket.ticket_number} Approved!",
            message=f"Your {ticket.category.name} application has been approved by HOD {hod.get_full_name()}."
        )

        # Trigger automatic attendance adjustment
        apply_attendance_adjustment(ticket, approving_user=hod, notes=reason)

    elif decision == 'REJECTED':
        ticket.status = TicketStatus.REJECTED
        ticket.save()

        TicketTimeline.objects.create(
            ticket=ticket,
            actor=hod,
            action="HOD Decision: Rejected",
            previous_status=TicketStatus.AWAITING_HOD_APPROVAL,
            new_status=TicketStatus.REJECTED,
            notes=f"Rejected by HOD {hod.get_full_name()}. Reason: {reason}"
        )

        notify_user(
            recipient=ticket.student.user,
            ticket=ticket,
            notification_type='REJECTED',
            title=f"Application {ticket.ticket_number} Rejected",
            message=f"Your application was rejected. Reason: {reason}. You may appeal within 5 working days."
        )

    elif decision == 'CLARIFICATION_REQUIRED':
        ticket.status = TicketStatus.NEED_CLARIFICATION
        ticket.clarification_requested_notes = reason
        ticket.save()

        TicketTimeline.objects.create(
            ticket=ticket,
            actor=hod,
            action="HOD Decision: Clarification Required",
            previous_status=TicketStatus.AWAITING_HOD_APPROVAL,
            new_status=TicketStatus.NEED_CLARIFICATION,
            notes=f"Clarification required by HOD: {reason}"
        )

        notify_user(
            recipient=ticket.student.user,
            ticket=ticket,
            notification_type='CLARIFICATION_REQUESTED',
            title=f"Clarification Needed: {ticket.ticket_number}",
            message=f"HOD {hod.get_full_name()} requested additional information: {reason}"
        )
    else:
        raise ValidationError("Invalid HOD decision.")

    return ticket


@transaction.atomic
def apply_attendance_adjustment(ticket: BenefitTicket, approving_user, notes: str = "") -> AttendanceAdjustment:
    """
    Applies non-destructive benefit adjustment to affected class sessions.
    - Sets AttendanceRecord.adjustment_status to APPROVED_OD or EXCUSED_MEDICAL.
    - Leaves physical_status intact (PRESENT / ABSENT).
    - Links records to AttendanceAdjustment model.
    - Transitions ticket status to ATTENDANCE_UPDATED.
    """
    student = ticket.student
    cat_type = ticket.category.category_type

    if cat_type in [BenefitCategoryType.MEDICAL, BenefitCategoryType.HOSPITALIZATION]:
        adj_type = 'EXCUSED_MEDICAL'
        record_status = AdjustmentStatus.EXCUSED_MEDICAL
    else:
        adj_type = 'APPROVED_OD'
        record_status = AdjustmentStatus.APPROVED_OD

    # Find conducted sessions for this student's department, semester, section in date range
    sessions_query = ClassSession.objects.filter(
        department=student.department,
        semester=student.semester,
        section=student.section,
        date__gte=ticket.start_date,
        date__lte=ticket.end_date,
        status=SessionStatus.CONDUCTED
    )

    if ticket.affected_subjects.exists():
        sessions_query = sessions_query.filter(subject__in=ticket.affected_subjects.all())

    conducted_sessions = list(sessions_query)

    # Find or update attendance records for student
    now_dt = timezone.now()
    affected_records = []
    for session in conducted_sessions:
        record, created = AttendanceRecord.objects.get_or_create(
            session=session,
            student=student,
            defaults={
                'physical_status': PhysicalAttendance.ABSENT,
                'adjustment_status': record_status,
                'adjustment_reason': f"Adjusted via approved ticket {ticket.ticket_number}",
                'adjustment_by': approving_user,
                'adjustment_at': now_dt,
                'remarks': f"Adjusted via ticket {ticket.ticket_number}"
            }
        )
        if not created:
            record.adjustment_status = record_status
            record.adjustment_reason = f"Adjusted via approved ticket {ticket.ticket_number}"
            record.adjustment_by = approving_user
            record.adjustment_at = now_dt
            record.remarks = f"{record.remarks or ''} | Adjusted via ticket {ticket.ticket_number}".strip(' | ')
            record.save()
        affected_records.append(record)

    adjustment, _ = AttendanceAdjustment.objects.update_or_create(
        ticket=ticket,
        defaults={
            'student': student,
            'adjustment_type': adj_type,
            'approved_by': approving_user,
            'reason': notes or ticket.hod_decision_reason or "Benefit ticket approval",
            'start_date': ticket.start_date,
            'end_date': ticket.end_date,
            'affected_sessions_count': len(affected_records),
            'policy_effect': f"Non-destructive benefit: {len(affected_records)} session(s) marked as {record_status}"
        }
    )

    if affected_records:
        adjustment.affected_records.set(affected_records)

    ticket.status = TicketStatus.ATTENDANCE_UPDATED
    ticket.save()

    TicketTimeline.objects.create(
        ticket=ticket,
        actor=approving_user,
        action="Attendance Adjustment Applied",
        previous_status=TicketStatus.APPROVED,
        new_status=TicketStatus.ATTENDANCE_UPDATED,
        notes=f"Updated {len(affected_records)} session(s) to {record_status} (Physical records preserved)."
    )

    notify_user(
        recipient=ticket.student.user,
        ticket=ticket,
        notification_type='ADJUSTMENT_APPLIED',
        title=f"Attendance Updated: {ticket.ticket_number}",
        message=f"{len(affected_records)} session(s) have been credited as {record_status} in your attendance records."
    )

    return adjustment


@transaction.atomic
def submit_clarification_response(ticket: BenefitTicket, student_user, response_notes: str, uploaded_file=None, document_type='CLARIFICATION_PROOF') -> BenefitTicket:
    """
    Allows student to respond to a clarification request.
    Does NOT overwrite previously uploaded evidence; adds new versioned TicketDocument.
    Transitions ticket back to UNDER_REVIEW / LECTURER_VERIFICATION.
    """
    if ticket.status != TicketStatus.NEED_CLARIFICATION:
        raise ValidationError("This ticket is not currently awaiting clarification.")

    ticket.clarification_response_notes = response_notes
    ticket.clarification_responded_at = timezone.now()

    # Determine next version number
    current_max = ticket.documents.order_by('-version').first()
    next_ver = (current_max.version + 1) if current_max else 2

    if uploaded_file:
        TicketDocument.objects.create(
            ticket=ticket,
            document_type=document_type,
            file=uploaded_file,
            original_filename=getattr(uploaded_file, 'name', 'clarification_doc'),
            file_size=getattr(uploaded_file, 'size', 0),
            version=next_ver,
            description="Clarification response evidence",
            uploaded_by=student_user
        )

    # Route back to reviewer or HOD
    if ticket.category.requires_lecturer_verification and not ticket.lecturer_reviewed_at:
        next_status = TicketStatus.LECTURER_VERIFICATION
    else:
        next_status = TicketStatus.AWAITING_HOD_APPROVAL

    ticket.status = next_status
    ticket.save()

    TicketTimeline.objects.create(
        ticket=ticket,
        actor=student_user,
        action="Clarification Submitted",
        previous_status=TicketStatus.NEED_CLARIFICATION,
        new_status=next_status,
        notes=f"Student clarification response: {response_notes}"
    )

    # Notify HOD / Lecturer
    if ticket.lecturer_reviewer:
        notify_user(
            recipient=ticket.lecturer_reviewer,
            ticket=ticket,
            notification_type='CLARIFICATION_SUBMITTED',
            title=f"Clarification Submitted for {ticket.ticket_number}",
            message=f"Student {ticket.student.usn} provided the requested clarification."
        )

    return ticket


@transaction.atomic
def submit_ticket_appeal(ticket: BenefitTicket, student_user, appeal_reason: str, uploaded_file=None) -> BenefitTicket:
    """
    Allows student to appeal a REJECTED ticket within 5 working days.
    Transitions ticket status to APPEALED for HOD re-evaluation.
    """
    if ticket.status != TicketStatus.REJECTED:
        raise ValidationError("Only rejected tickets can be appealed.")

    if ticket.is_appealed:
        raise ValidationError("This ticket has already been appealed once.")

    ticket.is_appealed = True
    ticket.appeal_reason = appeal_reason
    ticket.appeal_submitted_at = timezone.now()
    ticket.status = TicketStatus.APPEALED
    ticket.save()

    # Create TicketAppeal record if not already present
    from benefits.services.appeal_service import generate_appeal_number
    from benefits.models import TicketAppeal, AppealStatus
    from benefits.services.deadline_service import add_working_days
    dept = ticket.student.department if hasattr(ticket, 'student') and ticket.student else None
    appeal_deadline = add_working_days(timezone.now().date(), 7, department=dept)
    tz = timezone.get_current_timezone()
    deadline_dt = timezone.datetime.combine(appeal_deadline, timezone.datetime.min.time().replace(hour=23, minute=59, second=59), tzinfo=tz)
    TicketAppeal.objects.get_or_create(
        ticket=ticket,
        defaults={
            'appeal_number': generate_appeal_number(),
            'student': ticket.student,
            'appeal_reason': appeal_reason,
            'appeal_deadline': deadline_dt,
            'status': AppealStatus.PENDING,
        }
    )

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
            description="Appeal supporting evidence",
            uploaded_by=student_user
        )

    TicketTimeline.objects.create(
        ticket=ticket,
        actor=student_user,
        action="Appeal Submitted",
        previous_status=TicketStatus.REJECTED,
        new_status=TicketStatus.APPEALED,
        notes=f"Appeal Reason: {appeal_reason}"
    )

    # Notify HOD
    hod_users = User.objects.filter(
        role__in=HOD_EQUIVALENT_ROLES,
        department=ticket.student.department,
        is_active=True
    )
    for hod in hod_users:
        notify_user(
            recipient=hod,
            ticket=ticket,
            notification_type='APPEAL_SUBMITTED',
            title=f"Appeal Filed: {ticket.ticket_number}",
            message=f"Student {ticket.student.usn} filed an appeal on rejected ticket {ticket.ticket_number}."
        )

    return ticket
