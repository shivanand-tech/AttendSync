from django.utils import timezone
from django.db.models import Q
from accounts.models import UserRole
from accounts.permissions import HOD_EQUIVALENT_ROLES
from benefits.models import (
    BenefitTicket,
    TicketStatus,
    TicketPriority,
    TicketAppeal,
    AppealStatus,
    MedicalExceptionCase,
    ExceptionDecision,
    DeadlineExtension,
    ExtensionStatus,
)
from benefits.services.deadline_service import get_deadline_dossier, is_ticket_overdue


def annotate_ticket_metadata(ticket, now):
    """Enriches a ticket object with age and deadline dossier metrics."""
    created = ticket.created_at or now
    age_seconds = (now - created).total_seconds()
    ticket.age_days = int(age_seconds // 86400)
    ticket.age_hours = round(age_seconds / 3600.0, 1)
    ticket.dossier = get_deadline_dossier(ticket)
    
    # Priority CSS badge
    if ticket.priority == TicketPriority.URGENT:
        ticket.priority_badge_class = 'danger'
    elif ticket.priority == TicketPriority.HIGH:
        ticket.priority_badge_class = 'warning'
    elif ticket.priority == TicketPriority.NORMAL:
        ticket.priority_badge_class = 'info'
    else:
        ticket.priority_badge_class = 'secondary'
    return ticket


def get_reviewer_task_queues(user) -> dict:
    """
    Centralized reviewer task management engine.
    Constructs role-filtered, prioritized queues covering:
    - Lecturer pending reviews
    - Coordinator event participant verifications
    - HOD final approvals
    - Pending student clarifications
    - Overdue tickets
    - Active appeal reviews
    - Medical exception emergency reviews
    - Pending deadline extension requests
    """
    now = timezone.now()
    user_role = getattr(user, 'role', None)
    dept = getattr(user, 'department', None)

    # Base department filter if user is scoped to a department
    dept_filter = Q()
    if dept and user_role not in [UserRole.ADMIN]:
        dept_filter = Q(student__department=dept)

    # 1. Lecturer Pending Review Queue
    lecturer_tickets = []
    if user_role in [UserRole.LECTURER, UserRole.ADMIN]:
        lecturer_q = Q(
            status__in=[TicketStatus.SUBMITTED, TicketStatus.UNDER_REVIEW, TicketStatus.LECTURER_VERIFICATION]
        )
        if user_role == UserRole.LECTURER:
            lecturer_q &= (Q(assigned_lecturer=user) | dept_filter)
        lecturer_tickets = list(BenefitTicket.objects.filter(lecturer_q).select_related(
            'student', 'student__department', 'category', 'assigned_lecturer'
        ).order_by('-priority', 'created_at')[:50])
        for t in lecturer_tickets:
            annotate_ticket_metadata(t, now)

    # 2. Coordinator Pending Verification Queue
    coordinator_tickets = []
    if user_role in [UserRole.EVENT_COORDINATOR, UserRole.ADMIN]:
        coord_q = Q(linked_event__isnull=False, is_coordinator_verified=False) & ~Q(
            status__in=[TicketStatus.APPROVED, TicketStatus.REJECTED, TicketStatus.DRAFT]
        )
        coordinator_tickets = list(BenefitTicket.objects.filter(coord_q).select_related(
            'student', 'student__department', 'linked_event', 'category'
        ).order_by('-created_at')[:50])
        for t in coordinator_tickets:
            annotate_ticket_metadata(t, now)

    # 3. HOD Pending Approval Queue
    hod_tickets = []
    if user_role in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        hod_q = dept_filter & Q(status=TicketStatus.AWAITING_HOD_APPROVAL)
        hod_tickets = list(BenefitTicket.objects.filter(hod_q).select_related(
            'student', 'student__department', 'category', 'assigned_lecturer'
        ).order_by('-priority', 'created_at')[:50])
        for t in hod_tickets:
            annotate_ticket_metadata(t, now)

    # 4. Clarification Pending Queue
    clarification_tickets = []
    if user_role in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        clar_q = dept_filter & Q(status=TicketStatus.NEED_CLARIFICATION)
        clarification_tickets = list(BenefitTicket.objects.filter(clar_q).select_related(
            'student', 'student__department', 'category'
        ).order_by('created_at')[:50])
        for t in clarification_tickets:
            annotate_ticket_metadata(t, now)

    # 5. Overdue Review Queue
    overdue_tickets = []
    if user_role in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        active_q = dept_filter & ~Q(status__in=[TicketStatus.APPROVED, TicketStatus.REJECTED, TicketStatus.DRAFT])
        candidates = BenefitTicket.objects.filter(active_q).select_related(
            'student', 'student__department', 'category'
        ).order_by('-created_at')[:100]
        for t in candidates:
            if is_ticket_overdue(t):
                annotate_ticket_metadata(t, now)
                overdue_tickets.append(t)

    # 6. Appeal Review Queue
    appeal_cases = []
    if user_role in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        appeal_q = Q(status=AppealStatus.PENDING)
        if dept and user_role != UserRole.ADMIN:
            appeal_q &= Q(student__department=dept)
        appeal_cases = list(TicketAppeal.objects.filter(appeal_q).select_related(
            'ticket', 'student', 'student__department', 'ticket__category'
        ).order_by('submitted_at')[:50])
        for a in appeal_cases:
            created = a.submitted_at or now
            a.age_days = int((now - created).total_seconds() // 86400)
            a.ticket = annotate_ticket_metadata(a.ticket, now)

    # 7. Medical Exception Review Queue
    exception_cases = []
    if user_role in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        exc_q = Q(decision=ExceptionDecision.PENDING)
        if dept and user_role != UserRole.ADMIN:
            exc_q &= Q(ticket__student__department=dept)
        exception_cases = list(MedicalExceptionCase.objects.filter(exc_q).select_related(
            'ticket', 'ticket__student', 'ticket__student__department', 'ticket__category'
        ).order_by('-ticket__priority', 'created_at')[:50])
        for exc in exception_cases:
            created = exc.created_at or now
            exc.age_days = int((now - created).total_seconds() // 86400)
            exc.ticket = annotate_ticket_metadata(exc.ticket, now)

    # 8. Pending Deadline Extension Requests
    extension_requests = []
    if user_role in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        ext_q = Q(status=ExtensionStatus.PENDING)
        if dept and user_role != UserRole.ADMIN:
            ext_q &= Q(ticket__student__department=dept)
        extension_requests = list(DeadlineExtension.objects.filter(ext_q).select_related(
            'ticket', 'ticket__student', 'ticket__student__department', 'requestor'
        ).order_by('created_at')[:50])
        for ext in extension_requests:
            created = ext.created_at or now
            ext.age_days = int((now - created).total_seconds() // 86400)
            ext.ticket = annotate_ticket_metadata(ext.ticket, now)

    total_tasks = (
        len(lecturer_tickets) +
        len(coordinator_tickets) +
        len(hod_tickets) +
        len(clarification_tickets) +
        len(overdue_tickets) +
        len(appeal_cases) +
        len(exception_cases) +
        len(extension_requests)
    )

    return {
        'lecturer_pending': lecturer_tickets,
        'coordinator_pending': coordinator_tickets,
        'hod_pending': hod_tickets,
        'clarification_pending': clarification_tickets,
        'overdue_reviews': overdue_tickets,
        'appeal_reviews': appeal_cases,
        'exception_reviews': exception_cases,
        'extension_requests': extension_requests,
        'total_tasks': total_tasks,
    }
