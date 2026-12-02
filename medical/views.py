import uuid
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_POST
from django.contrib import messages
from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, FileResponse, Http404

from accounts.models import UserRole
from accounts.permissions import HOD_EQUIVALENT_ROLES, is_hod_equivalent
from core.services import get_client_ip
from benefits.models import BenefitTicket
from .models import (
    MedicalDocument,
    MedicalAccessAction,
    OCRProcessingStatus,
    HumanVerificationStatus,
)
from .forms import (
    MedicalDocumentUploadForm,
    MedicalTranscriptionCorrectionForm,
    MedicalVerificationForm,
)
from .services.document_service import (
    create_medical_document,
    run_ocr_for_document,
    save_reviewer_corrections,
    verify_medical_document,
    log_medical_access,
)
from .services.pdf_generator import generate_medical_transcription_pdf


def get_medical_document_or_404(doc_identifier) -> MedicalDocument:
    """Retrieves MedicalDocument by either UUID or human-readable document_id (MED-YYYY-NNNNN)."""
    try:
        val = uuid.UUID(str(doc_identifier))
        return get_object_or_404(
            MedicalDocument.objects.select_related('student', 'student__department', 'ticket', 'uploaded_by', 'verified_by'),
            id=val
        )
    except (ValueError, AttributeError):
        return get_object_or_404(
            MedicalDocument.objects.select_related('student', 'student__department', 'ticket', 'uploaded_by', 'verified_by'),
            document_id=doc_identifier
        )


def check_medical_access(user, document: MedicalDocument, for_editing: bool = False):
    """
    Strict medical privacy gatekeeper (Phase 6 Requirement 8).
    - Event Coordinators: BLOCKED (403 Forbidden).
    - Students: View-only access to their own documents. Cannot view others. Cannot edit or verify.
    - Assigned Lecturer / Lecturer in student's department: Allowed.
    - HOD in student's department: Allowed.
    - Admin: Allowed.
    """
    if not user.is_authenticated:
        return False, "Authentication required to access medical records."

    # Event coordinators are strictly forbidden from accessing private medical health data
    if getattr(user, 'role', None) == UserRole.EVENT_COORDINATOR:
        return False, "Event Coordinators are not authorized to view confidential medical evidence."

    if getattr(user, 'is_superuser', False) or getattr(user, 'role', None) == UserRole.ADMIN:
        return True, ""

    if getattr(user, 'role', None) == UserRole.STUDENT:
        if for_editing:
            return False, "Students cannot edit medical transcriptions or submit verification decisions."
        student_profile = getattr(user, 'student_profile', None)
        if student_profile and document.student_id == student_profile.id:
            return True, ""
        return False, "Access denied. You can only view your own confidential medical documents."

    if is_hod_equivalent(user):
        student_dept = document.student.department
        if user.department == student_dept:
            return True, ""
        return False, "HODs can only access medical documents for students within their department."

    if getattr(user, 'role', None) == UserRole.LECTURER:
        if document.ticket.assigned_lecturer_id == user.id:
            return True, ""
        if user.department == document.student.department:
            return True, ""
        return False, "Lecturers can only access medical evidence for assigned students within their department."

    return False, "Unauthorized access."


@login_required
def document_upload_view(request, ticket_id):
    """
    Allows a student (or authorized staff) to upload medical evidence attached to a ticket.
    Supports versioning and triggers automated handwriting OCR.
    """
    ticket = get_object_or_404(BenefitTicket.objects.select_related('student'), id=ticket_id)
    user = request.user
    ip_address = get_client_ip(request)

    # Permission check: Student owner or staff
    is_owner = (user.role == UserRole.STUDENT and hasattr(user, 'student_profile') and ticket.student == user.student_profile)
    is_staff = (user.role in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN] or user.is_superuser)

    if not (is_owner or is_staff):
        raise PermissionDenied("You do not have permission to upload medical documents for this ticket.")

    if request.method == 'POST':
        form = MedicalDocumentUploadForm(request.POST, request.FILES)
        if form.is_valid():
            try:
                uploaded_file = form.cleaned_data['file']
                doc_type = form.cleaned_data['document_type']
                doc = create_medical_document(
                    ticket=ticket,
                    uploaded_file=uploaded_file,
                    uploaded_by=user,
                    document_type=doc_type,
                    auto_run_ocr=True,
                    ip_address=ip_address
                )
                messages.success(
                    request,
                    f"Medical document {doc.document_id} (Version {doc.version}) uploaded and OCR processed successfully."
                )
                return redirect('medical:side_by_side_review', document_id=doc.document_id)
            except ValidationError as e:
                form.add_error('file', e.message if hasattr(e, 'message') else str(e))
    else:
        form = MedicalDocumentUploadForm()

    existing_docs = MedicalDocument.objects.filter(ticket=ticket).order_by('-version')

    return render(request, 'medical/document_upload.html', {
        'ticket': ticket,
        'form': form,
        'existing_docs': existing_docs,
    })


@login_required
def side_by_side_review_view(request, document_id):
    """
    Side-by-side review interface (Requirement 5).
    Left pane: Original scanned document viewer (zoom, rotate, page nav).
    Right pane: OCR extracted text, structured clinical fields, confidence scores,
    and human verification controls.
    """
    document = get_medical_document_or_404(document_id)
    ip_address = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', '')

    allowed, reason = check_medical_access(request.user, document, for_editing=False)
    if not allowed:
        raise PermissionDenied(reason)

    # Log document view
    log_medical_access(
        document=document,
        user=request.user,
        action=MedicalAccessAction.VIEW_SCAN,
        ip_address=ip_address,
        user_agent=user_agent,
        notes="User accessed side-by-side review interface."
    )

    can_edit = (request.user.role in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN] or request.user.is_superuser)

    # Populate correction form with current or human-corrected values
    correction_initial = {
        'patient_name': document.patient_name,
        'document_date': document.document_date,
        'doctor_name': document.doctor_name,
        'hospital_or_clinic': document.hospital_or_clinic,
        'diagnosis_wording': document.diagnosis_wording,
        'recommended_rest_start': document.recommended_rest_start,
        'recommended_rest_end': document.recommended_rest_end,
        'admission_date': document.admission_date,
        'discharge_date': document.discharge_date,
        'medications_wording': document.medications_wording,
        'final_transcription_text': document.final_transcription_text or document.raw_extracted_text,
    }
    correction_form = MedicalTranscriptionCorrectionForm(initial=correction_initial)

    verification_initial = {
        'verification_status': document.human_verification_status if document.human_verification_status in [
            HumanVerificationStatus.VERIFIED,
            HumanVerificationStatus.REJECTED,
            HumanVerificationStatus.CLARIFICATION_REQUESTED
        ] else HumanVerificationStatus.VERIFIED,
        'verification_notes': document.verification_notes or ""
    }
    verification_form = MedicalVerificationForm(initial=verification_initial)

    # Version history of all uploads for this ticket
    all_versions = MedicalDocument.objects.filter(ticket=document.ticket).order_by('-version')

    # Audit access logs (visible to staff)
    access_logs = document.access_logs.all()[:10] if can_edit else []

    return render(request, 'medical/side_by_side_review.html', {
        'document': document,
        'ticket': document.ticket,
        'can_edit': can_edit,
        'correction_form': correction_form,
        'verification_form': verification_form,
        'all_versions': all_versions,
        'access_logs': access_logs,
    })


@login_required
@require_POST
def save_corrections_view(request, document_id):
    """
    Saves human corrections for transcribed clinical fields and updates typeset PDF.
    Only authorized reviewers (Lecturer, HOD, Admin) can edit.
    """
    document = get_medical_document_or_404(document_id)
    allowed, reason = check_medical_access(request.user, document, for_editing=True)
    if not allowed:
        raise PermissionDenied(reason)

    form = MedicalTranscriptionCorrectionForm(request.POST)
    if form.is_valid():
        corrections_dict = {
            'patient_name': form.cleaned_data['patient_name'],
            'doctor_name': form.cleaned_data['doctor_name'],
            'hospital_or_clinic': form.cleaned_data['hospital_or_clinic'],
            'diagnosis_wording': form.cleaned_data['diagnosis_wording'],
        }
        if form.cleaned_data.get('document_date'):
            document.document_date = form.cleaned_data['document_date']
        if form.cleaned_data.get('recommended_rest_start'):
            document.recommended_rest_start = form.cleaned_data['recommended_rest_start']
        if form.cleaned_data.get('recommended_rest_end'):
            document.recommended_rest_end = form.cleaned_data['recommended_rest_end']
        if form.cleaned_data.get('admission_date'):
            document.admission_date = form.cleaned_data['admission_date']
        if form.cleaned_data.get('discharge_date'):
            document.discharge_date = form.cleaned_data['discharge_date']
        if form.cleaned_data.get('medications_wording'):
            document.medications_wording = form.cleaned_data['medications_wording']

        final_text = form.cleaned_data.get('final_transcription_text', '')
        ip_address = get_client_ip(request)

        save_reviewer_corrections(
            document=document,
            reviewer_user=request.user,
            corrections_dict=corrections_dict,
            final_text=final_text,
            notes="Reviewer submitted corrections via side-by-side interface.",
            ip_address=ip_address
        )
        messages.success(request, f"Transcription corrections for {document.document_id} saved and PDF re-typeset.")
    else:
        messages.error(request, "Failed to save corrections. Please verify field formats.")

    return redirect('medical:side_by_side_review', document_id=document.document_id)


@login_required
@require_POST
def verify_document_view(request, document_id):
    """
    Records human verification decision on the medical evidence.
    AI never automatically verifies or rejects.
    """
    document = get_medical_document_or_404(document_id)
    allowed, reason = check_medical_access(request.user, document, for_editing=True)
    if not allowed:
        raise PermissionDenied(reason)

    form = MedicalVerificationForm(request.POST)
    if form.is_valid():
        status = form.cleaned_data['verification_status']
        notes = form.cleaned_data['verification_notes']
        ip_address = get_client_ip(request)

        verify_medical_document(
            document=document,
            reviewer_user=request.user,
            status=status,
            notes=notes,
            ip_address=ip_address
        )
        messages.success(
            request,
            f"Document {document.document_id} marked as {document.get_human_verification_status_display()}."
        )
    else:
        messages.error(request, "Verification requires official review remarks.")

    return redirect('medical:side_by_side_review', document_id=document.document_id)


@login_required
def download_transcription_pdf_view(request, document_id):
    """
    Serves the typeset AI transcription PDF with prominent disclaimer banner.
    Logs access strictly.
    """
    document = get_medical_document_or_404(document_id)
    allowed, reason = check_medical_access(request.user, document, for_editing=False)
    if not allowed:
        raise PermissionDenied(reason)

    ip_address = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', '')

    log_medical_access(
        document=document,
        user=request.user,
        action=MedicalAccessAction.DOWNLOAD_PDF,
        ip_address=ip_address,
        user_agent=user_agent,
        notes="Downloaded typeset transcription PDF."
    )

    if not document.transcription_pdf or not document.transcription_pdf.storage.exists(document.transcription_pdf.name):
        # Generate on the fly if needed
        pdf_file = generate_medical_transcription_pdf(document)
        document.transcription_pdf.save(pdf_file.name, pdf_file, save=True)

    response = FileResponse(
        document.transcription_pdf.open('rb'),
        content_type='application/pdf'
    )
    response['Content-Disposition'] = f'inline; filename="{document.document_id}_transcription.pdf"'
    return response


@login_required
def serve_original_scan_view(request, document_id):
    """
    Secure file streaming for original scans from private storage.
    Enforces privacy access checks and logs access.
    """
    document = get_medical_document_or_404(document_id)
    allowed, reason = check_medical_access(request.user, document, for_editing=False)
    if not allowed:
        raise PermissionDenied(reason)

    ip_address = get_client_ip(request)
    user_agent = request.META.get('HTTP_USER_AGENT', '')

    log_medical_access(
        document=document,
        user=request.user,
        action=MedicalAccessAction.VIEW_SCAN,
        ip_address=ip_address,
        user_agent=user_agent,
        notes="Streamed original medical file."
    )

    if not document.original_file or not document.original_file.storage.exists(document.original_file.name):
        raise Http404("Original medical document file not found.")

    ext = document.original_filename.split('.')[-1].lower() if document.original_filename else ""
    mime_types = {
        'pdf': 'application/pdf',
        'png': 'image/png',
        'jpg': 'image/jpeg',
        'jpeg': 'image/jpeg'
    }
    content_type = mime_types.get(ext, 'application/octet-stream')

    response = FileResponse(
        document.original_file.open('rb'),
        content_type=content_type
    )
    response['Content-Disposition'] = f'inline; filename="{document.original_filename}"'
    return response


@login_required
@require_POST
def retry_ocr_view(request, document_id):
    """
    Retries handwriting OCR processing in case of prior failure or updated provider.
    Staff/Admin only.
    """
    document = get_medical_document_or_404(document_id)
    allowed, reason = check_medical_access(request.user, document, for_editing=True)
    if not allowed:
        raise PermissionDenied(reason)

    ip_address = get_client_ip(request)
    log_medical_access(
        document=document,
        user=request.user,
        action=MedicalAccessAction.RETRY_OCR,
        ip_address=ip_address,
        notes="Triggered manual OCR retry."
    )

    run_ocr_for_document(document, ip_address=ip_address)
    messages.info(request, f"OCR re-processing completed with status: {document.get_ocr_status_display()}.")
    return redirect('medical:side_by_side_review', document_id=document.document_id)
