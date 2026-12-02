import csv
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.core.exceptions import ValidationError, PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q, Count
from django.http import HttpResponse, FileResponse, Http404
from django.utils import timezone

from core.services import log_audit
from accounts.models import UserRole
from accounts.permissions import HOD_EQUIVALENT_ROLES, is_hod_equivalent
from academic.models import StudentProfile
from .models import (
    Event,
    EventType,
    EventStatus,
    EventApprovalStatus,
    EventImportBatch,
    EventParticipant,
    ImportProcessingStatus,
    MatchingStatus,
    VerificationStatus,
)
from .forms import (
    EventForm,
    EventImportUploadForm,
    BatchCertificationForm,
)
from .services import (
    process_and_create_import_batch,
    commit_import_batch,
    certify_event_batch,
)


def can_manage_events(user):
    return user.is_authenticated and (user.role in [UserRole.EVENT_COORDINATOR, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN] or user.is_superuser)


# -------------------------------------------------------------
# Event Views
# -------------------------------------------------------------

@login_required
def event_list(request):
    """
    Catalog of institutional events.
    Accessible to all logged-in roles (Students, Faculty, Coordinators, HOD, Admin).
    """
    events = Event.objects.all().select_related('category', 'created_by').annotate(
        participant_count=Count('participants')
    )

    query = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    type_filter = request.GET.get('type', '').strip()

    if query:
        events = events.filter(
            Q(name__icontains=query) |
            Q(code__icontains=query) |
            Q(organizer__icontains=query) |
            Q(institution__icontains=query)
        )
    if status_filter:
        events = events.filter(event_status=status_filter)
    if type_filter:
        events = events.filter(event_type=type_filter)

    paginator = Paginator(events, 12)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'events/event_list.html', {
        'page_obj': page_obj,
        'query': query,
        'selected_status': status_filter,
        'selected_type': type_filter,
        'event_types': EventType.choices,
        'event_statuses': EventStatus.choices,
        'can_manage': can_manage_events(request.user),
    })


@login_required
def event_detail(request, event_id):
    """
    Detailed event dossier, participant roster, and import batches.
    """
    event = get_object_or_404(
        Event.objects.select_related('category', 'created_by', 'approved_by'),
        id=event_id
    )

    # Participants
    participants = event.participants.all().select_related('student', 'student__department', 'source_batch')
    p_query = request.GET.get('pq', '').strip()
    p_status = request.GET.get('pstatus', '').strip()

    if p_query:
        participants = participants.filter(
            Q(usn__icontains=p_query) |
            Q(student_name_in_source__icontains=p_query)
        )
    if p_status:
        participants = participants.filter(verification_status=p_status)

    p_paginator = Paginator(participants, 20)
    participants_page = p_paginator.get_page(request.GET.get('p_page'))

    # Import Batches
    batches = event.import_batches.all().select_related('uploaded_by', 'certified_by')

    # Metrics
    stats = {
        'total_participants': event.participants.count(),
        'verified_participants': event.participants.filter(verification_status=VerificationStatus.VERIFIED).count(),
        'flagged_participants': event.participants.filter(verification_status=VerificationStatus.FLAGGED).count(),
        'import_batches': batches.count(),
    }

    # Student personal participation check
    user_participant = None
    if request.user.role == UserRole.STUDENT and hasattr(request.user, 'student_profile'):
        user_participant = event.participants.filter(usn=request.user.student_profile.usn).first()

    return render(request, 'events/event_detail.html', {
        'event': event,
        'stats': stats,
        'participants_page': participants_page,
        'batches': batches,
        'p_query': p_query,
        'selected_p_status': p_status,
        'verification_statuses': VerificationStatus.choices,
        'can_manage': can_manage_events(request.user),
        'user_participant': user_participant,
    })


@login_required
def event_create(request):
    """Create a new event."""
    if not can_manage_events(request.user):
        raise PermissionDenied("Only Event Coordinators, HOD, and Administrators can create events.")

    if request.method == 'POST':
        form = EventForm(request.POST)
        if form.is_valid():
            event = form.save(commit=False)
            event.created_by = request.user
            if is_hod_equivalent(request.user) or request.user.role == UserRole.ADMIN:
                event.approval_status = EventApprovalStatus.APPROVED
                event.approved_by = request.user
                event.approved_at = timezone.now()
            event.save()
            form.save_m2m()
            messages.success(request, f"Event '{event.name}' ({event.code}) created successfully.")
            return redirect('events:event_detail', event_id=event.id)
    else:
        form = EventForm()

    return render(request, 'events/event_form.html', {
        'form': form,
        'title': 'Create New Event'
    })


@login_required
def event_edit(request, event_id):
    """Edit event details."""
    if not can_manage_events(request.user):
        raise PermissionDenied("Only Event Coordinators, HOD, and Administrators can edit events.")

    event = get_object_or_404(Event, id=event_id)
    if request.method == 'POST':
        form = EventForm(request.POST, instance=event)
        if form.is_valid():
            form.save()
            messages.success(request, f"Event '{event.name}' updated successfully.")
            return redirect('events:event_detail', event_id=event.id)
    else:
        form = EventForm(instance=event)

    return render(request, 'events/event_form.html', {
        'form': form,
        'title': f"Edit Event: {event.name}",
        'event': event,
    })


# -------------------------------------------------------------
# Participant Import & Preview Views
# -------------------------------------------------------------

@login_required
def event_import_upload(request, event_id):
    """Upload participant roster (PDF, Excel, CSV) for an event."""
    if not can_manage_events(request.user):
        raise PermissionDenied("Only Event Coordinators, HOD, and Administrators can import participant rosters.")

    event = get_object_or_404(Event, id=event_id)

    if request.method == 'POST':
        form = EventImportUploadForm(request.POST, request.FILES)
        if form.is_valid():
            custom_mapping = {}
            if form.cleaned_data.get('custom_usn_col') is not None:
                custom_mapping['usn'] = form.cleaned_data['custom_usn_col']
            if form.cleaned_data.get('custom_name_col') is not None:
                custom_mapping['name'] = form.cleaned_data['custom_name_col']

            try:
                batch = process_and_create_import_batch(
                    event=event,
                    uploaded_file=form.cleaned_data['file'],
                    uploaded_by=request.user,
                    custom_mapping=custom_mapping if custom_mapping else None
                )
                messages.info(request, f"File parsed successfully. Review extracted rows and matching diagnostics below.")
                return redirect('events:batch_preview', batch_id=batch.id)
            except ValidationError as e:
                form.add_error(None, e.message if hasattr(e, 'message') else str(e))
    else:
        form = EventImportUploadForm()

    return render(request, 'events/import_upload.html', {
        'event': event,
        'form': form,
    })


@login_required
def batch_preview(request, batch_id):
    """
    Import Preview step:
    Displays file summary, match statistics, and extracted rows before committing.
    Allows coordinator to confirm name mismatches.
    """
    if not can_manage_events(request.user):
        raise PermissionDenied("Only Event Coordinators, HOD, and Administrators can view import previews.")

    batch = get_object_or_404(
        EventImportBatch.objects.select_related('event', 'uploaded_by'),
        id=batch_id
    )

    if batch.processing_status == ImportProcessingStatus.COMMITTED:
        messages.info(request, "This import batch has already been committed to participants.")
        return redirect('events:event_detail', event_id=batch.event.id)

    # Optional filter for preview rows
    filter_status = request.GET.get('status', '').strip()
    preview_rows = batch.preview_data or []

    if filter_status:
        preview_rows = [r for r in preview_rows if r.get('match_status') == filter_status]

    return render(request, 'events/batch_preview.html', {
        'batch': batch,
        'event': batch.event,
        'preview_rows': preview_rows,
        'total_rows_count': len(batch.preview_data or []),
        'selected_filter': filter_status,
        'matching_statuses': MatchingStatus.choices,
    })


@login_required
def batch_commit(request, batch_id):
    """
    Commit parsed and reviewed rows into EventParticipant records.
    """
    if not can_manage_events(request.user):
        raise PermissionDenied("Only Event Coordinators, HOD, and Administrators can commit import batches.")

    batch = get_object_or_404(EventImportBatch, id=batch_id)

    if request.method == 'POST':
        # Get list of overridden indices checked in preview
        overridden = request.POST.getlist('override_indices')
        overridden_indices = [int(i) for i in overridden if i.isdigit()]

        try:
            created_count = commit_import_batch(
                batch=batch,
                committing_user=request.user,
                overridden_indices=overridden_indices
            )
            messages.success(
                request,
                f"Import batch {batch.batch_id} committed successfully! {created_count} participant record(s) processed."
            )
            return redirect('events:event_detail', event_id=batch.event.id)
        except ValidationError as e:
            messages.error(request, str(e))
            return redirect('events:batch_preview', batch_id=batch.id)

    return redirect('events:batch_preview', batch_id=batch.id)


@login_required
def batch_certify(request, batch_id):
    """Coordinator officially certifies participant list."""
    if not can_manage_events(request.user):
        raise PermissionDenied("Only Event Coordinators, HOD, and Administrators can certify event batches.")

    batch = get_object_or_404(EventImportBatch, id=batch_id)

    if request.method == 'POST':
        form = BatchCertificationForm(request.POST)
        if form.is_valid():
            certify_event_batch(
                batch=batch,
                certifying_user=request.user,
                notes=form.cleaned_data['certification_notes']
            )
            messages.success(request, f"Batch {batch.batch_id} officially certified! All linked participants verified.")
        else:
            messages.error(request, "Please confirm the certification declaration.")
    return redirect('events:event_detail', event_id=batch.event.id)


# -------------------------------------------------------------
# Import History & Reports
# -------------------------------------------------------------

@login_required
def import_history_list(request):
    """Audit log of all event participant imports across the institution."""
    if not can_manage_events(request.user):
        raise PermissionDenied("Only Event Coordinators, HOD, and Administrators can view import history.")

    batches = EventImportBatch.objects.all().select_related('event', 'uploaded_by', 'certified_by')
    query = request.GET.get('q', '').strip()
    if query:
        batches = batches.filter(
            Q(batch_id__icontains=query) |
            Q(file_name__icontains=query) |
            Q(event__name__icontains=query) |
            Q(event__code__icontains=query)
        )

    paginator = Paginator(batches, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'events/import_history.html', {
        'page_obj': page_obj,
        'query': query,
    })


@login_required
def export_participants_csv(request, event_id):
    """Exports event participants to CSV format."""
    event = get_object_or_404(Event, id=event_id)
    participants = event.participants.all().select_related('student', 'student__department')

    response = HttpResponse(content_type='text/csv')
    response['Content-Disposition'] = f'attachment; filename="Participants_{event.code}.csv"'

    writer = csv.writer(response)
    writer.writerow([
        'USN', 'Student Name (Source)', 'Database Full Name', 'Department',
        'Semester', 'Match Status', 'Verification Status', 'Role',
        'Participation Dates', 'Sessions', 'Verified By'
    ])

    for p in participants:
        writer.writerow([
            p.usn,
            p.student_name_in_source,
            p.student.full_name if p.student else 'N/A',
            p.student.department.code if p.student and p.student.department else 'N/A',
            p.student.semester if p.student else 'N/A',
            p.get_match_status_display(),
            p.get_verification_status_display(),
            p.participation_role,
            p.participation_dates,
            p.sessions,
            p.verified_by.get_full_name() if p.verified_by else 'Unverified'
        ])

    return response


@login_required
def participant_toggle_verify(request, participant_id):
    """Toggle participant verification status."""
    if not can_manage_events(request.user):
        raise PermissionDenied("Only Event Coordinators, HOD, and Administrators can verify participants.")

    participant = get_object_or_404(EventParticipant, id=participant_id)
    if participant.verification_status == VerificationStatus.VERIFIED:
        participant.verification_status = VerificationStatus.FLAGGED
        participant.verified_by = None
        participant.verified_at = None
    else:
        participant.verification_status = VerificationStatus.VERIFIED
        participant.verified_by = request.user
        participant.verified_at = timezone.now()
    participant.save()

    messages.success(request, f"Participant {participant.usn} status set to {participant.get_verification_status_display()}.")
    return redirect('events:event_detail', event_id=participant.event.id)


@login_required
def batch_file_download(request, batch_id):
    """
    Secure file streaming for event participant list uploads.
    Enforces authorization: Coordinators, HOD, and Admins only.
    """
    import uuid
    try:
        val = uuid.UUID(str(batch_id))
        batch = get_object_or_404(EventImportBatch.objects.select_related('event'), id=val)
    except (ValueError, AttributeError):
        batch = get_object_or_404(EventImportBatch.objects.select_related('event'), batch_id=batch_id)

    user = request.user
    if not (user.role in [UserRole.EVENT_COORDINATOR, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN] or user.is_superuser):
        raise PermissionDenied("You do not have permission to download event import files.")

    if not batch.file or not batch.file.storage.exists(batch.file.name):
        raise Http404("Event import file not found.")

    log_audit(
        action='EVENT_BATCH_FILE_DOWNLOADED',
        request=request,
        user=user,
        target_model='EventImportBatch',
        target_record_id=str(batch.batch_id),
        reason=f"Downloaded source file {batch.file_name} for event {batch.event.code}",
        metadata={'batch_id': batch.batch_id, 'file_name': batch.file_name}
    )

    response = FileResponse(batch.file.open('rb'))
    response['Content-Disposition'] = f'attachment; filename="{batch.file_name}"'
    return response
