import datetime
from datetime import timedelta
from django.utils import timezone
from django.db.models import Q
from benefits.models import (
    BenefitCategory,
    BenefitCategoryType,
    DeadlineRuleType,
    BenefitTicket,
    AcademicHoliday,
    DeadlineExtension,
    ExtensionStatus,
    TicketStatus,
)


def is_holiday(check_date: datetime.date, department=None) -> bool:
    """
    Checks if a given calendar date is designated as an institutional holiday.
    Checks college-wide holidays (department=None) and department-specific holidays.
    """
    query = Q(holiday_date=check_date, is_active=True)
    if department:
        query &= (Q(department=department) | Q(department__isnull=True))
    else:
        query &= Q(department__isnull=True)
    return AcademicHoliday.objects.filter(query).exists()


def is_working_day(check_date: datetime.date, department=None) -> bool:
    """
    Returns True if check_date is a standard business working day (Monday - Friday)
    and is not registered in the AcademicHoliday calendar.
    """
    if check_date.weekday() >= 5:  # 5=Saturday, 6=Sunday
        return False
    return not is_holiday(check_date, department=department)


def add_working_days(start_date: datetime.date, num_days: int, department=None) -> datetime.date:
    """
    Adds business working days to start_date, strictly skipping weekends and institutional holidays.
    If start_date falls on a weekend or holiday, rolls forward to the first valid working day first.
    """
    current = start_date
    while not is_working_day(current, department=department):
        current += timedelta(days=1)
    
    added = 0
    while added < num_days:
        current += timedelta(days=1)
        if is_working_day(current, department=department):
            added += 1
    return current


def calculate_category_deadline(
    category: BenefitCategory,
    start_date: datetime.date,
    end_date: datetime.date,
    grace_period_days: int = 0,
    department=None
) -> datetime.datetime:
    """
    Centralized deadline calculation service enforcing institutional working-day rules.
    Respects PRE_EVENT, POST_RETURN, POST_EVENT, and FLEXIBLE_EXCEPTION rules,
    skips weekends and institutional holidays, and sets time to end of day 23:59:59.
    """
    days = (category.standard_deadline_days or 5) + max(0, grace_period_days)
    rule = category.deadline_rule

    if rule == DeadlineRuleType.PRE_EVENT:
        # Pre-event: submission required prior to the event start
        deadline_date = start_date
    elif rule == DeadlineRuleType.POST_RETURN or rule == DeadlineRuleType.POST_EVENT:
        base_date = end_date or start_date
        deadline_date = add_working_days(base_date, days, department=department)
    elif rule == DeadlineRuleType.FLEXIBLE_EXCEPTION:
        base_date = end_date or start_date
        # Extended allowance window for medical/emergency exceptions
        deadline_date = add_working_days(base_date, days * 2, department=department)
    else:
        base_date = end_date or start_date
        deadline_date = add_working_days(base_date, days, department=department)

    tz = timezone.get_current_timezone()
    deadline_dt = datetime.datetime.combine(
        deadline_date,
        datetime.time(23, 59, 59),
        tzinfo=tz
    )
    return deadline_dt


def get_effective_deadline(ticket: BenefitTicket) -> datetime.datetime:
    """
    Returns the active effective deadline for a ticket, accounting for any
    approved DeadlineExtension records.
    """
    latest_extension = ticket.deadline_extensions.filter(
        status=ExtensionStatus.APPROVED,
        extended_deadline__isnull=False
    ).order_by('-extended_deadline').first()

    if latest_extension:
        return latest_extension.extended_deadline
    return ticket.calculated_deadline


def is_ticket_overdue(ticket: BenefitTicket) -> bool:
    """
    Determines if a ticket is past its effective deadline and still in an active,
    un-finalized state.
    """
    terminal_statuses = [
        TicketStatus.APPROVED,
        TicketStatus.REJECTED,
        TicketStatus.DRAFT,
    ]
    if ticket.status in terminal_statuses:
        return False

    effective_deadline = get_effective_deadline(ticket)
    if not effective_deadline:
        return False
    return timezone.now() > effective_deadline


def get_deadline_dossier(ticket: BenefitTicket) -> dict:
    """
    Generates a structured status dossier for a ticket's deadline,
    used across Student Portal, Lecturer review, and HOD Command Center.
    """
    effective_deadline = get_effective_deadline(ticket)
    now = timezone.now()
    
    has_approved_extension = ticket.deadline_extensions.filter(status=ExtensionStatus.APPROVED).exists()
    has_pending_extension = ticket.deadline_extensions.filter(status=ExtensionStatus.PENDING).exists()
    is_exception = ticket.exception_requested or ticket.status == TicketStatus.EXCEPTION_REVIEW

    if not effective_deadline:
        return {
            'effective_deadline': None,
            'is_overdue': False,
            'hours_remaining': 0,
            'days_remaining': 0,
            'urgency': 'HEALTHY',
            'has_approved_extension': has_approved_extension,
            'has_pending_extension': has_pending_extension,
            'is_exception': is_exception,
            'status_label': 'No Deadline Set'
        }

    is_overdue = now > effective_deadline
    time_diff = effective_deadline - now
    hours_remaining = time_diff.total_seconds() / 3600.0
    days_remaining = time_diff.days

    if is_overdue:
        urgency = 'EXPIRED'
        status_label = 'Overdue'
    elif hours_remaining <= 24:
        urgency = 'EXPIRING_TODAY'
        status_label = 'Expires Today'
    elif hours_remaining <= 48:
        urgency = 'WARNING_48H'
        status_label = '48h Warning'
    else:
        urgency = 'HEALTHY'
        status_label = f'{days_remaining}d remaining'

    return {
        'effective_deadline': effective_deadline,
        'original_deadline': ticket.calculated_deadline,
        'is_overdue': is_overdue,
        'hours_remaining': round(hours_remaining, 1),
        'days_remaining': days_remaining,
        'urgency': urgency,
        'has_approved_extension': has_approved_extension,
        'has_pending_extension': has_pending_extension,
        'is_exception': is_exception,
        'status_label': status_label,
    }
