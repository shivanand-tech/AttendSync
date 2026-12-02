from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError, PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.http import FileResponse, Http404
from django.utils import timezone

from core.services import log_audit
from accounts.models import UserRole
from accounts.permissions import HOD_EQUIVALENT_ROLES, is_hod_equivalent
from academic.models import StudentProfile, LecturerProfile, SubjectAssignment
from .models import (
    BenefitCategory,
    BenefitTicket,
    TicketStatus,
    TicketPriority,
    TicketDocument,
    TicketTimeline,
    AttendanceAdjustment,
    TicketNotification,
)
from .forms import (
    BenefitApplicationForm,
    ClarificationResponseForm,
    LecturerReviewForm,
    HODDecisionForm,
    TicketAppealForm,
    BenefitCategoryForm,
)
from .services.ticket_service import (
    create_benefit_ticket,
    process_lecturer_review,
    process_hod_decision,
    submit_clarification_response,
    submit_ticket_appeal,
)


def get_student_profile(user):
    try:
        return user.student_profile
    except (StudentProfile.DoesNotExist, AttributeError):
        return None


def get_lecturer_profile(user):
    try:
        return user.lecturer_profile
    except (LecturerProfile.DoesNotExist, AttributeError):
        return None


# -------------------------------------------------------------
# Student Views
# -------------------------------------------------------------

@login_required
def student_ticket_list(request):
    """List of benefit applications submitted by the logged-in student."""
    student = get_student_profile(request.user)
    if not student and request.user.role == UserRole.STUDENT:
        messages.error(request, "Student profile not found. Please contact administration.")
        return redirect('core:dashboard_router')
    elif not student and request.user.role != UserRole.STUDENT:
        # Non-students redirect to their respective ticket views
        if request.user.role == UserRole.LECTURER:
            return redirect('benefits:lecturer_ticket_list')
        elif request.user.role in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
            return redirect('benefits:hod_ticket_list')
        return redirect('core:dashboard_router')

    tickets = BenefitTicket.objects.filter(student=student).select_related('category')

    # Search & Filters
    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    category_filter = request.GET.get('category', '').strip()

    if query:
        tickets = tickets.filter(
            Q(ticket_number__icontains=query) |
            Q(title__icontains=query) |
            Q(organization_or_institution__icontains=query)
        )
    if status_filter:
        tickets = tickets.filter(status=status_filter)
    if category_filter:
        tickets = tickets.filter(category_id=category_filter)

    # Counts
    all_student_tickets = BenefitTicket.objects.filter(student=student)
    stats = {
        'total': all_student_tickets.count(),
        'pending': all_student_tickets.filter(status__in=[
            TicketStatus.SUBMITTED, TicketStatus.LECTURER_VERIFICATION,
            TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.UNDER_REVIEW,
            TicketStatus.EXCEPTION_REVIEW
        ]).count(),
        'clarification': all_student_tickets.filter(status=TicketStatus.NEED_CLARIFICATION).count(),
        'approved': all_student_tickets.filter(status__in=[TicketStatus.APPROVED, TicketStatus.ATTENDANCE_UPDATED]).count(),
        'rejected': all_student_tickets.filter(status=TicketStatus.REJECTED).count(),
    }

    paginator = Paginator(tickets, 10)
    page_obj = paginator.get_page(request.GET.get('page'))
    categories = BenefitCategory.objects.filter(is_active=True)

    return render(request, 'benefits/student_tickets.html', {
        'student': student,
        'page_obj': page_obj,
        'stats': stats,
        'categories': categories,
        'status_choices': TicketStatus.choices,
        'query': query,
        'selected_status': status_filter,
        'selected_category': category_filter,
    })


@login_required
def ticket_apply(request):
    """Form to submit a new benefit application."""
    student = get_student_profile(request.user)
    if not student:
        messages.error(request, "Only registered students can apply for attendance benefits.")
        return redirect('core:dashboard_router')

    if request.method == 'POST':
        form = BenefitApplicationForm(request.POST, request.FILES, student=student)
        if form.is_valid():
            try:
                ticket = create_benefit_ticket(
                    student=student,
                    category=form.cleaned_data['category'],
                    title=form.cleaned_data['title'],
                    organization_or_institution=form.cleaned_data['organization_or_institution'],
                    description=form.cleaned_data['description'],
                    start_date=form.cleaned_data['start_date'],
                    end_date=form.cleaned_data['end_date'],
                    periods_affected=form.cleaned_data['periods_affected'],
                    affected_subjects=form.cleaned_data['affected_subjects'],
                    student_comments=form.cleaned_data['student_comments'],
                    declaration_confirmed=form.cleaned_data['declaration_confirmed'],
                    uploaded_file=form.cleaned_data['primary_document'],
                    document_type=form.cleaned_data['document_type'],
                    late_submission_reason=form.cleaned_data.get('late_submission_reason', ''),
                    is_late=form.cleaned_data.get('is_late', False),
                    linked_event=form.cleaned_data.get('linked_event'),
                    actor=request.user
                )
                messages.success(request, f"Application {ticket.ticket_number} created successfully! Status: {ticket.get_status_display()}.")
                return redirect('benefits:ticket_detail', ticket_id=ticket.id)
            except ValidationError as e:
                form.add_error(None, e.message if hasattr(e, 'message') else str(e))
    else:
        initial = {}
        event_id = request.GET.get('event_id')
        if event_id:
            from events.models import Event
            event_obj = Event.objects.filter(id=event_id).first()
            if event_obj:
                initial['linked_event'] = event_obj
                initial['title'] = event_obj.name
                initial['organization_or_institution'] = event_obj.organizer
                initial['start_date'] = event_obj.start_date
                initial['end_date'] = event_obj.end_date
                initial['description'] = event_obj.description
                if event_obj.category:
                    initial['category'] = event_obj.category
        form = BenefitApplicationForm(initial=initial, student=student)

    return render(request, 'benefits/ticket_apply.html', {
        'student': student,
        'form': form,
    })


@login_required
def ticket_detail(request, ticket_id):
    """Detailed view of a ticket, evidence, timeline audit trail, and actions."""
    ticket = get_object_or_404(
        BenefitTicket.objects.select_related('student', 'student__department', 'category', 'hod_decision_by', 'lecturer_reviewer'),
        id=ticket_id
    )

    # Permission check: Student owner, Lecturer in student's dept, HOD of student's dept, or Admin
    user = request.user
    is_owner = (user.role == UserRole.STUDENT and hasattr(user, 'student_profile') and ticket.student == user.student_profile)
    is_hod = (is_hod_equivalent(user) and user.department == ticket.student.department)
    is_admin = (user.role == UserRole.ADMIN or user.is_superuser)
    is_lecturer = (user.role == UserRole.LECTURER and (ticket.assigned_lecturer == user or user.department == ticket.student.department))

    if not (is_owner or is_hod or is_admin or is_lecturer):
        raise PermissionDenied("You do not have permission to view this ticket.")

    documents = ticket.documents.all()
    timeline = ticket.timeline_entries.all()
    adjustment = getattr(ticket, 'attendance_adjustment', None)

    from benefits.services.deadline_service import get_deadline_dossier
    deadline_dossier = get_deadline_dossier(ticket)
    extensions = ticket.deadline_extensions.all()
    exception_case = getattr(ticket, 'medical_exception_case', None)
    appeal_dossier = getattr(ticket, 'appeal_dossier', None)

    clarification_form = None
    appeal_form = None

    if is_owner and ticket.status == TicketStatus.NEED_CLARIFICATION:
        clarification_form = ClarificationResponseForm()

    if is_owner and ticket.status == TicketStatus.REJECTED and not ticket.is_appealed:
        appeal_form = TicketAppealForm()

    return render(request, 'benefits/ticket_detail.html', {
        'ticket': ticket,
        'documents': documents,
        'timeline': timeline,
        'adjustment': adjustment,
        'deadline_dossier': deadline_dossier,
        'extensions': extensions,
        'exception_case': exception_case,
        'appeal_dossier': appeal_dossier,
        'clarification_form': clarification_form,
        'appeal_form': appeal_form,
        'is_owner': is_owner,
        'is_hod': is_hod,
        'is_lecturer': is_lecturer,
        'is_admin': is_admin,
    })


@login_required
def ticket_clarification_submit(request, ticket_id):
    """Handle student response to clarification request."""
    ticket = get_object_or_404(BenefitTicket, id=ticket_id)
    student = get_student_profile(request.user)

    if not student or ticket.student != student:
        raise PermissionDenied("Only the ticket owner can provide clarification.")

    if request.method == 'POST':
        form = ClarificationResponseForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                submit_clarification_response(
                    ticket=ticket,
                    student_user=request.user,
                    response_notes=form.cleaned_data['clarification_notes'],
                    uploaded_file=form.cleaned_data.get('additional_document')
                )
                messages.success(request, f"Clarification submitted for {ticket.ticket_number}. Under review.")
            except ValidationError as e:
                messages.error(request, str(e))
        else:
            messages.error(request, "Please provide valid clarification details.")

    return redirect('benefits:ticket_detail', ticket_id=ticket.id)


@login_required
def ticket_appeal_submit(request, ticket_id):
    """Handle student appeal on rejected ticket."""
    ticket = get_object_or_404(BenefitTicket, id=ticket_id)
    student = get_student_profile(request.user)

    if not student or ticket.student != student:
        raise PermissionDenied("Only the ticket owner can appeal this ticket.")

    if request.method == 'POST':
        form = TicketAppealForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                submit_ticket_appeal(
                    ticket=ticket,
                    student_user=request.user,
                    appeal_reason=form.cleaned_data['appeal_reason'],
                    uploaded_file=form.cleaned_data.get('appeal_document')
                )
                messages.success(request, f"Appeal submitted for {ticket.ticket_number}. Awaiting HOD review.")
            except ValidationError as e:
                messages.error(request, str(e))
        else:
            messages.error(request, "Please provide a valid appeal explanation.")

    return redirect('benefits:ticket_detail', ticket_id=ticket.id)


# -------------------------------------------------------------
# Lecturer Views
# -------------------------------------------------------------

@login_required
def lecturer_ticket_list(request):
    """List tickets requiring lecturer review for their subjects/department."""
    if request.user.role not in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only faculty members can access review queues.")

    lecturer = get_lecturer_profile(request.user)
    dept = request.user.department

    # Find subjects assigned to this lecturer
    assigned_subject_ids = []
    if lecturer:
        assigned_subject_ids = list(SubjectAssignment.objects.filter(
            lecturer=lecturer,
            is_active=True
        ).values_list('subject_id', flat=True))

    tickets = BenefitTicket.objects.filter(
        Q(assigned_lecturer=request.user) |
        Q(affected_subjects__in=assigned_subject_ids) |
        Q(student__department=dept)
    ).distinct().select_related('student', 'category')

    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()

    if query:
        tickets = tickets.filter(
            Q(ticket_number__icontains=query) |
            Q(student__usn__icontains=query) |
            Q(student__full_name__icontains=query)
        )
    if status_filter:
        tickets = tickets.filter(status=status_filter)
    else:
        # Default prioritize items needing lecturer attention
        pending_tickets = tickets.filter(status__in=[TicketStatus.LECTURER_VERIFICATION, TicketStatus.UNDER_REVIEW])
        other_tickets = tickets.exclude(status__in=[TicketStatus.LECTURER_VERIFICATION, TicketStatus.UNDER_REVIEW])
        tickets = pending_tickets | other_tickets

    paginator = Paginator(tickets, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'benefits/lecturer_tickets.html', {
        'page_obj': page_obj,
        'status_choices': TicketStatus.choices,
        'selected_status': status_filter,
        'query': query,
    })


@login_required
def lecturer_ticket_review(request, ticket_id):
    """Lecturer reviews ticket, checks student attendance, and submits recommendation."""
    if request.user.role not in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only faculty members can review tickets.")

    ticket = get_object_or_404(BenefitTicket.objects.select_related('student', 'student__department'), id=ticket_id)

    if ticket.student.user_id == request.user.id:
        raise PermissionDenied("You cannot review or approve your own benefit application.")

    if request.user.role == UserRole.LECTURER:
        if ticket.assigned_lecturer_id != request.user.id and request.user.department != ticket.student.department:
            raise PermissionDenied("You are only authorized to review tickets assigned to you or within your department.")

    if request.method == 'POST':
        form = LecturerReviewForm(request.POST)
        if form.is_valid():
            try:
                process_lecturer_review(
                    ticket=ticket,
                    lecturer=request.user,
                    recommendation=form.cleaned_data['recommendation'],
                    comments=form.cleaned_data['comments']
                )
                messages.success(request, f"Review submitted for {ticket.ticket_number}.")
                return redirect('benefits:lecturer_ticket_list')
            except ValidationError as e:
                messages.error(request, str(e))
    else:
        form = LecturerReviewForm()

    documents = ticket.documents.all()
    timeline = ticket.timeline_entries.all()

    return render(request, 'benefits/lecturer_review.html', {
        'ticket': ticket,
        'documents': documents,
        'timeline': timeline,
        'form': form,
    })


# -------------------------------------------------------------
# HOD Views
# -------------------------------------------------------------

@login_required
def hod_ticket_list(request):
    """Department HOD ticket dashboard with approval queues, exception reviews, and stats."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can access HOD benefit dashboard.")

    dept = request.user.department
    tickets = BenefitTicket.objects.all().select_related('student', 'category', 'lecturer_reviewer')
    if dept and is_hod_equivalent(request.user):
        tickets = tickets.filter(student__department=dept)

    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    tab = request.GET.get('tab', 'pending')  # pending, exceptions, all

    if query:
        tickets = tickets.filter(
            Q(ticket_number__icontains=query) |
            Q(student__usn__icontains=query) |
            Q(student__full_name__icontains=query) |
            Q(title__icontains=query)
        )

    if tab == 'pending':
        tickets = tickets.filter(status__in=[TicketStatus.AWAITING_HOD_APPROVAL, TicketStatus.SUBMITTED])
    elif tab == 'exceptions':
        tickets = tickets.filter(status__in=[TicketStatus.EXCEPTION_REVIEW, TicketStatus.APPEALED])
    elif status_filter:
        tickets = tickets.filter(status=status_filter)

    counts = {
        'awaiting_approval': BenefitTicket.objects.filter(
            student__department=dept if dept else None,
            status=TicketStatus.AWAITING_HOD_APPROVAL
        ).count() if dept else BenefitTicket.objects.filter(status=TicketStatus.AWAITING_HOD_APPROVAL).count(),
        'exceptions': BenefitTicket.objects.filter(
            student__department=dept if dept else None,
            status__in=[TicketStatus.EXCEPTION_REVIEW, TicketStatus.APPEALED]
        ).count() if dept else BenefitTicket.objects.filter(status__in=[TicketStatus.EXCEPTION_REVIEW, TicketStatus.APPEALED]).count(),
        'total': BenefitTicket.objects.filter(student__department=dept).count() if dept else BenefitTicket.objects.count(),
    }

    paginator = Paginator(tickets, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'benefits/hod_tickets.html', {
        'page_obj': page_obj,
        'tab': tab,
        'counts': counts,
        'status_choices': TicketStatus.choices,
        'selected_status': status_filter,
        'query': query,
    })


@login_required
def hod_ticket_review(request, ticket_id):
    """HOD reviews application dossier, lecturer comments, and grants approval/rejection."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can perform ticket decisions.")

    ticket = get_object_or_404(BenefitTicket.objects.select_related('student', 'student__department'), id=ticket_id)

    if ticket.student.user_id == request.user.id:
        raise PermissionDenied("You cannot approve or reject your own benefit application.")

    if is_hod_equivalent(request.user) and request.user.department and ticket.student.department != request.user.department:
        raise PermissionDenied("HODs can only adjudicate benefit tickets within their own department.")

    if request.method == 'POST':
        form = HODDecisionForm(request.POST)
        if form.is_valid():
            try:
                process_hod_decision(
                    ticket=ticket,
                    hod=request.user,
                    decision=form.cleaned_data['decision'],
                    reason=form.cleaned_data['reason'],
                    grant_exception=form.cleaned_data.get('grant_exception', False)
                )
                messages.success(request, f"Decision recorded for {ticket.ticket_number}. Attendance adjustments applied if approved.")
                return redirect('benefits:hod_ticket_list')
            except ValidationError as e:
                messages.error(request, str(e))
    else:
        initial = {}
        if ticket.status == TicketStatus.EXCEPTION_REVIEW:
            initial['grant_exception'] = True
        form = HODDecisionForm(initial=initial)

    documents = ticket.documents.all()
    timeline = ticket.timeline_entries.all()

    return render(request, 'benefits/hod_review.html', {
        'ticket': ticket,
        'documents': documents,
        'timeline': timeline,
        'form': form,
    })


# -------------------------------------------------------------
# Category Configuration Views (HOD / Admin)
# -------------------------------------------------------------

@login_required
def category_list(request):
    """List configurable benefit categories and rules."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can configure benefit categories.")

    categories = BenefitCategory.objects.all().order_by('name')
    return render(request, 'benefits/category_list.html', {'categories': categories})


@login_required
def category_create(request):
    """Create a new benefit category."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can configure benefit categories.")

    if request.method == 'POST':
        form = BenefitCategoryForm(request.POST)
        if form.is_valid():
            category = form.save(commit=False)
            if is_hod_equivalent(request.user) and not category.department:
                category.department = request.user.department
            category.save()
            messages.success(request, f"Category '{category.name}' created.")
            return redirect('benefits:category_list')
    else:
        form = BenefitCategoryForm()

    return render(request, 'benefits/category_form.html', {'form': form, 'title': 'Create Benefit Category'})


@login_required
def category_edit(request, category_id):
    """Edit an existing benefit category."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can configure benefit categories.")

    category = get_object_or_404(BenefitCategory, id=category_id)
    if request.method == 'POST':
        form = BenefitCategoryForm(request.POST, instance=category)
        if form.is_valid():
            form.save()
            messages.success(request, f"Category '{category.name}' updated.")
            return redirect('benefits:category_list')
    else:
        form = BenefitCategoryForm(instance=category)

    return render(request, 'benefits/category_form.html', {'form': form, 'title': f"Edit Category: {category.name}"})


# -------------------------------------------------------------
# Phase 9: Deadline Extensions, Exceptions, Appeals & Task Hub
# -------------------------------------------------------------

@login_required
def ticket_request_extension(request, ticket_id):
    """Allows student or lecturer to request a formal deadline extension on a ticket."""
    ticket = get_object_or_404(BenefitTicket, id=ticket_id)
    student = get_student_profile(request.user)

    # Permission check: Student owner or assigned lecturer
    is_owner = (student and ticket.student == student)
    is_assigned_lecturer = (request.user.role == UserRole.LECTURER and ticket.assigned_lecturer == request.user)
    is_admin = (request.user.role == UserRole.ADMIN)

    if not (is_owner or is_assigned_lecturer or is_admin):
        raise PermissionDenied("You do not have permission to request an extension for this ticket.")

    if request.method == 'POST':
        try:
            requested_days = int(request.POST.get('requested_days', 3))
            reason = request.POST.get('reason', '').strip()
            from benefits.services.extension_service import request_deadline_extension
            extension = request_deadline_extension(
                ticket=ticket,
                requestor_user=request.user,
                requested_days=requested_days,
                reason=reason
            )
            messages.success(request, f"Extension request (+{requested_days} days) submitted for {ticket.ticket_number}. Awaiting HOD review.")
        except (ValueError, ValidationError) as e:
            messages.error(request, str(e))

    return redirect('benefits:ticket_detail', ticket_id=ticket.id)


@login_required
def review_deadline_extension_view(request, extension_id):
    """HOD/Admin reviews and approves or rejects a deadline extension."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can adjudicate deadline extensions.")

    from benefits.models import DeadlineExtension
    extension = get_object_or_404(DeadlineExtension.objects.select_related('ticket__student__department'), id=extension_id)
    if is_hod_equivalent(request.user) and request.user.department and extension.ticket.student.department != request.user.department:
        raise PermissionDenied("You can only adjudicate deadline extensions within your own department.")

    if request.method == 'POST':
        decision = request.POST.get('decision', '').strip()
        decision_notes = request.POST.get('decision_notes', '').strip()
        granted_days_str = request.POST.get('granted_days', '')
        granted_days = int(granted_days_str) if granted_days_str.isdigit() else None

        try:
            from benefits.services.extension_service import review_deadline_extension
            review_deadline_extension(
                extension=extension,
                reviewer_user=request.user,
                decision=decision,
                decision_notes=decision_notes,
                granted_days=granted_days
            )
            messages.success(request, f"Extension decision ({decision}) recorded for ticket {extension.ticket.ticket_number}.")
        except (ValueError, ValidationError) as e:
            messages.error(request, str(e))

    return redirect('benefits:ticket_detail', ticket_id=extension.ticket.id)


@login_required
def review_medical_exception_view(request, exception_id):
    """HOD/Admin adjudicates a medical exception case."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can adjudicate medical exceptions.")

    from benefits.models import MedicalExceptionCase
    exception_case = get_object_or_404(MedicalExceptionCase.objects.select_related('ticket__student__department'), id=exception_id)
    if is_hod_equivalent(request.user) and request.user.department and exception_case.ticket.student.department != request.user.department:
        raise PermissionDenied("You can only adjudicate medical exceptions within your own department.")

    if request.method == 'POST':
        decision = request.POST.get('decision', '').strip()
        decision_notes = request.POST.get('decision_notes', '').strip()

        try:
            from benefits.services.exception_service import review_medical_exception
            review_medical_exception(
                exception_case=exception_case,
                reviewer_user=request.user,
                decision=decision,
                decision_notes=decision_notes
            )
            messages.success(request, f"Medical exception decision ({decision}) recorded for ticket {exception_case.ticket.ticket_number}.")
        except (ValueError, ValidationError) as e:
            messages.error(request, str(e))

    return redirect('benefits:ticket_detail', ticket_id=exception_case.ticket.id)


@login_required
def review_ticket_appeal_view(request, appeal_id):
    """HOD/Admin adjudicates a student appeal."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can adjudicate appeals.")

    from benefits.models import TicketAppeal
    appeal = get_object_or_404(TicketAppeal.objects.select_related('student__department'), id=appeal_id)
    if is_hod_equivalent(request.user) and request.user.department and appeal.student.department != request.user.department:
        raise PermissionDenied("You can only adjudicate appeals within your own department.")

    if request.method == 'POST':
        decision = request.POST.get('decision', '').strip()
        decision_reason = request.POST.get('decision_reason', '').strip()

        try:
            from benefits.services.appeal_service import review_ticket_appeal
            review_ticket_appeal(
                appeal=appeal,
                reviewer_user=request.user,
                decision=decision,
                decision_reason=decision_reason
            )
            messages.success(request, f"Appeal decision ({decision}) recorded for appeal {appeal.appeal_number}.")
        except (ValueError, ValidationError) as e:
            messages.error(request, str(e))

    return redirect('benefits:ticket_detail', ticket_id=appeal.ticket.id)


@login_required
def reviewer_tasks_view(request):
    """Unified Reviewer Task Hub providing prioritized queues across all roles."""
    if request.user.role not in [UserRole.LECTURER, UserRole.EVENT_COORDINATOR, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Access restricted to authorized reviewers and coordinators.")

    from benefits.services.task_queue_service import get_reviewer_task_queues
    queues = get_reviewer_task_queues(request.user)

    return render(request, 'benefits/reviewer_tasks.html', {
        'queues': queues,
        'user_role': request.user.role,
    })


@login_required
def holiday_calendar_view(request):
    """Displays institutional academic holiday calendar."""
    from benefits.models import AcademicHoliday
    holidays = AcademicHoliday.objects.all().order_by('holiday_date')
    return render(request, 'benefits/holiday_calendar.html', {
        'holidays': holidays,
        'is_admin': request.user.role in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN],
    })


@login_required
def holiday_create_view(request):
    """Allows HOD or Admin to register a new academic holiday."""
    if request.user.role not in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN]:
        raise PermissionDenied("Only HOD or Admin can add academic holidays.")

    from benefits.models import AcademicHoliday
    if request.method == 'POST':
        name = request.POST.get('name', '').strip()
        holiday_date_str = request.POST.get('holiday_date', '').strip()
        description = request.POST.get('description', '').strip()

        if name and holiday_date_str:
            import datetime
            try:
                holiday_date = datetime.date.fromisoformat(holiday_date_str)
                dept = request.user.department if is_hod_equivalent(request.user) else None
                AcademicHoliday.objects.create(
                    name=name,
                    holiday_date=holiday_date,
                    department=dept,
                    description=description,
                    is_active=True
                )
                messages.success(request, f"Academic holiday '{name}' on {holiday_date} registered.")
                return redirect('benefits:holiday_calendar')
            except ValueError:
                messages.error(request, "Invalid date format. Use YYYY-MM-DD.")
        else:
            messages.error(request, "Holiday name and date are mandatory.")

    return render(request, 'benefits/holiday_form.html')


@login_required
def ticket_document_download(request, document_id):
    """
    Secure file streaming for ticket evidence documents from private storage.
    Enforces role-based access checks and records audit logs.
    """
    doc = get_object_or_404(
        TicketDocument.objects.select_related('ticket', 'ticket__student', 'ticket__student__department'),
        id=document_id
    )
    ticket = doc.ticket
    user = request.user

    is_owner = (user.role == UserRole.STUDENT and hasattr(user, 'student_profile') and ticket.student == user.student_profile)
    is_hod = (is_hod_equivalent(user) and user.department == ticket.student.department)
    is_admin = (user.role == UserRole.ADMIN or user.is_superuser)
    is_lecturer = (user.role == UserRole.LECTURER and (ticket.assigned_lecturer == user or user.department == ticket.student.department))

    if not (is_owner or is_hod or is_admin or is_lecturer):
        raise PermissionDenied("You do not have permission to download this evidence document.")

    if not doc.file or not doc.file.storage.exists(doc.file.name):
        raise Http404("Document file not found.")

    log_audit(
        action='TICKET_DOCUMENT_DOWNLOADED',
        request=request,
        user=user,
        target_model='TicketDocument',
        target_record_id=str(doc.id),
        reason=f"Downloaded evidence file {doc.original_filename} for ticket {ticket.ticket_number}",
        metadata={'ticket_number': ticket.ticket_number, 'filename': doc.original_filename}
    )

    response = FileResponse(doc.file.open('rb'))
    response['Content-Disposition'] = f'inline; filename="{doc.original_filename}"'
    return response

