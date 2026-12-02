import hashlib
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError

from events.models import (
    Event,
    EventImportBatch,
    EventParticipant,
    ImportFileType,
    ImportProcessingStatus,
    MatchingStatus,
    ParticipantSource,
    VerificationStatus
)
from events.parsers import (
    parse_pdf_participants,
    parse_excel_participants,
    parse_csv_participants
)
from .matching_service import match_student_row


def generate_batch_id() -> str:
    """Generates server-side unique import batch ID: EIB-YYYY-NNNNN."""
    year = timezone.now().year
    prefix = f"EIB-{year}-"
    last_batch = EventImportBatch.objects.filter(batch_id__startswith=prefix).order_by('-batch_id').first()
    if last_batch:
        try:
            seq = int(last_batch.batch_id.split('-')[-1]) + 1
        except (ValueError, IndexError):
            seq = EventImportBatch.objects.filter(batch_id__startswith=prefix).count() + 1
    else:
        seq = 1

    candidate = f"{prefix}{seq:05d}"
    while EventImportBatch.objects.filter(batch_id=candidate).exists():
        seq += 1
        candidate = f"{prefix}{seq:05d}"
    return candidate


def compute_file_hash(file_obj) -> str:
    """Computes SHA-256 hash of file content."""
    hasher = hashlib.sha256()
    if hasattr(file_obj, 'seek'):
        file_obj.seek(0)
    for chunk in file_obj.chunks() if hasattr(file_obj, 'chunks') else [file_obj.read()]:
        hasher.update(chunk)
    if hasattr(file_obj, 'seek'):
        file_obj.seek(0)
    return hasher.hexdigest()


@transaction.atomic
def process_and_create_import_batch(
    event: Event,
    uploaded_file,
    uploaded_by,
    custom_mapping: dict = None
) -> EventImportBatch:
    """
    Handles file upload, parses participant entries, runs matching engine,
    and constructs import preview diagnostics.
    """
    file_name = getattr(uploaded_file, 'name', 'upload')
    ext = file_name.split('.')[-1].lower()

    if ext == 'pdf':
        file_type = ImportFileType.PDF
    elif ext == 'xlsx':
        file_type = ImportFileType.EXCEL
    elif ext == 'csv':
        file_type = ImportFileType.CSV
    else:
        raise ValidationError("Unsupported file extension. Only .pdf, .xlsx, and .csv files are permitted.")

    file_hash = compute_file_hash(uploaded_file)
    batch_id = generate_batch_id()

    # 1. Parse raw participant rows from file
    if file_type == ImportFileType.PDF:
        raw_rows, diagnostics = parse_pdf_participants(uploaded_file)
    elif file_type == ImportFileType.EXCEL:
        raw_rows, diagnostics = parse_excel_participants(uploaded_file, custom_mapping=custom_mapping)
    else:
        raw_rows, diagnostics = parse_csv_participants(uploaded_file, custom_mapping=custom_mapping)

    # 2. Run matching engine on extracted rows
    preview_data = []
    seen_usns = set()

    matched_count = 0
    name_mismatch_count = 0
    not_found_count = 0
    duplicate_count = 0
    invalid_count = 0

    for idx, row in enumerate(raw_rows):
        status, student, diag = match_student_row(row, seen_usns)
        
        preview_entry = {
            'index': idx + 1,
            'source_row': row.get('source_row', f"Row {idx+1}"),
            'source_usn': diag['source_usn'],
            'source_name': diag['source_name'],
            'matched_usn': diag['matched_usn'],
            'matched_name': diag['matched_name'],
            'student_id': student.id if student else None,
            'department': diag['department'],
            'semester': diag['semester'],
            'role': row.get('role', 'Participant'),
            'dates': row.get('dates') or str(event.start_date),
            'sessions': row.get('sessions') or "All Day",
            'match_status': status,
            'warning': diag.get('warning', ''),
            'overridden': False
        }

        if status == MatchingStatus.EXACT_MATCH:
            matched_count += 1
        elif status == MatchingStatus.NAME_MISMATCH:
            name_mismatch_count += 1
        elif status == MatchingStatus.STUDENT_NOT_FOUND:
            not_found_count += 1
        elif status == MatchingStatus.DUPLICATE_ENTRY:
            duplicate_count += 1
        elif status in [MatchingStatus.INVALID_USN, MatchingStatus.MISSING_USN]:
            invalid_count += 1

        preview_data.append(preview_entry)

    # 3. Save batch record
    batch = EventImportBatch.objects.create(
        batch_id=batch_id,
        event=event,
        file=uploaded_file,
        file_name=file_name,
        file_hash=file_hash,
        file_type=file_type,
        uploaded_by=uploaded_by,
        processing_status=ImportProcessingStatus.PARSED,
        total_rows=len(preview_data),
        matched_count=matched_count,
        name_mismatch_count=name_mismatch_count,
        not_found_count=not_found_count,
        duplicate_count=duplicate_count,
        invalid_count=invalid_count,
        column_mapping=diagnostics.get('detected_mapping', {}),
        preview_data=preview_data
    )

    return batch


@transaction.atomic
def commit_import_batch(batch: EventImportBatch, committing_user, overridden_indices: list = None) -> int:
    """
    Commits reviewed preview rows into EventParticipant records.
    Allows coordinator to confirm name mismatches with override flags.
    Never duplicates participants for the same event and USN.
    """
    if batch.processing_status == ImportProcessingStatus.COMMITTED:
        raise ValidationError("This import batch has already been committed.")

    overridden_indices = set(overridden_indices or [])
    created_count = 0
    event = batch.event

    source_type_map = {
        ImportFileType.PDF: ParticipantSource.COORDINATOR_IMPORT_PDF,
        ImportFileType.EXCEL: ParticipantSource.COORDINATOR_IMPORT_EXCEL,
        ImportFileType.CSV: ParticipantSource.COORDINATOR_IMPORT_CSV,
    }
    part_source = source_type_map.get(batch.file_type, ParticipantSource.COORDINATOR_IMPORT_EXCEL)

    for entry in batch.preview_data:
        idx = entry.get('index')
        match_status = entry.get('match_status')
        usn = entry.get('source_usn')

        # Skip rows with missing or invalid USN
        if not usn or match_status in [MatchingStatus.MISSING_USN, MatchingStatus.INVALID_USN, MatchingStatus.DUPLICATE_ENTRY]:
            continue

        student_id = entry.get('student_id')
        is_override = (idx in overridden_indices) or entry.get('overridden', False)

        # Determine verification status
        if match_status == MatchingStatus.EXACT_MATCH or is_override:
            verification_status = VerificationStatus.VERIFIED
            verified_by = committing_user
            verified_at = timezone.now()
        else:
            verification_status = VerificationStatus.FLAGGED
            verified_by = None
            verified_at = None

        participant, created = EventParticipant.objects.update_or_create(
            event=event,
            usn=usn,
            defaults={
                'student_id': student_id,
                'student_name_in_source': entry.get('source_name', ''),
                'match_status': match_status,
                'name_mismatch_overridden': is_override,
                'source_batch': batch,
                'participant_source': part_source,
                'participation_dates': entry.get('dates') or str(event.start_date),
                'sessions': entry.get('sessions') or "All Day",
                'participation_role': entry.get('role', 'Participant'),
                'verification_status': verification_status,
                'verified_by': verified_by,
                'verified_at': verified_at,
                'comments': f"Imported via {batch.batch_id} ({batch.file_name})"
            }
        )
        if created:
            created_count += 1

    batch.processing_status = ImportProcessingStatus.COMMITTED
    batch.committed_at = timezone.now()
    batch.committed_by = committing_user
    batch.save()

    return created_count


@transaction.atomic
def certify_event_batch(batch: EventImportBatch, certifying_user, notes: str = "") -> EventImportBatch:
    """
    Certifies all participants in this batch as officially verified by the coordinator.
    """
    batch.is_certified = True
    batch.certified_by = certifying_user
    batch.certified_at = timezone.now()
    batch.certification_notes = notes
    batch.save()

    # Update all linked participants to VERIFIED
    EventParticipant.objects.filter(
        source_batch=batch,
        verification_status__in=[VerificationStatus.PENDING_VERIFICATION, VerificationStatus.FLAGGED]
    ).update(
        verification_status=VerificationStatus.VERIFIED,
        verified_by=certifying_user,
        verified_at=timezone.now(),
        comments=f"{notes} (Certified by coordinator {certifying_user.get_full_name()})".strip()
    )

    return batch
