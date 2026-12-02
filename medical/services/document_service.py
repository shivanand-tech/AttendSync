import hashlib
from django.db import transaction
from django.utils import timezone
from django.core.exceptions import ValidationError
from django.core.files.base import ContentFile

from medical.models import (
    MedicalDocument,
    MedicalDocumentType,
    OCRProcessingStatus,
    HumanVerificationStatus,
    MedicalAccessLog,
    MedicalAccessAction
)
from medical.ocr.factory import get_ocr_provider
from .pdf_generator import generate_medical_transcription_pdf
from benefits.models import TicketTimeline


def generate_medical_document_id() -> str:
    """Generates server-side unique document ID: MED-YYYY-NNNNN."""
    year = timezone.now().year
    prefix = f"MED-{year}-"
    last_doc = MedicalDocument.objects.filter(document_id__startswith=prefix).order_by('-document_id').first()
    if last_doc:
        try:
            seq = int(last_doc.document_id.split('-')[-1]) + 1
        except (ValueError, IndexError):
            seq = MedicalDocument.objects.filter(document_id__startswith=prefix).count() + 1
    else:
        seq = 1

    candidate = f"{prefix}{seq:05d}"
    while MedicalDocument.objects.filter(document_id=candidate).exists():
        seq += 1
        candidate = f"{prefix}{seq:05d}"
    return candidate


def compute_file_hash(file_obj) -> str:
    hasher = hashlib.sha256()
    if hasattr(file_obj, 'seek'):
        file_obj.seek(0)
    for chunk in file_obj.chunks() if hasattr(file_obj, 'chunks') else [file_obj.read()]:
        hasher.update(chunk)
    if hasattr(file_obj, 'seek'):
        file_obj.seek(0)
    return hasher.hexdigest()


def log_medical_access(document, user, action, ip_address=None, user_agent="", notes=""):
    """Audits access to sensitive medical records."""
    MedicalAccessLog.objects.create(
        document=document,
        user=user if getattr(user, 'is_authenticated', False) else None,
        action=action,
        ip_address=ip_address,
        user_agent=user_agent[:255] if user_agent else "",
        notes=notes
    )


@transaction.atomic
def create_medical_document(
    ticket,
    uploaded_file,
    uploaded_by,
    document_type=MedicalDocumentType.MEDICAL_CERTIFICATE,
    auto_run_ocr=True,
    ip_address=None
) -> MedicalDocument:
    """
    Creates a new versioned MedicalDocument for a student benefit ticket.
    Preserves prior versions and runs provider-independent OCR.
    """
    file_name = getattr(uploaded_file, 'name', 'medical_proof')
    ext = file_name.split('.')[-1].lower()
    if ext not in ['pdf', 'png', 'jpg', 'jpeg']:
        raise ValidationError("Only .pdf, .png, .jpg, and .jpeg medical files are permitted.")

    file_size = getattr(uploaded_file, 'size', 0)
    if file_size > 10 * 1024 * 1024:
        raise ValidationError("File size exceeds 10MB limit.")

    file_hash = compute_file_hash(uploaded_file)
    student = ticket.student

    # Determine version: check prior uploads for this ticket
    existing_docs = MedicalDocument.objects.filter(ticket=ticket).order_by('-version')
    if existing_docs.exists():
        latest = existing_docs.first()
        version = latest.version + 1
        # Mark previous versions as not latest
        existing_docs.update(is_latest=False)
    else:
        version = 1

    doc_id = generate_medical_document_id()

    doc = MedicalDocument.objects.create(
        document_id=doc_id,
        ticket=ticket,
        student=student,
        document_type=document_type,
        original_file=uploaded_file,
        original_filename=file_name,
        file_hash=file_hash,
        file_size=file_size,
        version=version,
        is_latest=True,
        uploaded_by=uploaded_by,
        ocr_status=OCRProcessingStatus.PENDING,
        human_verification_status=HumanVerificationStatus.UNREVIEWED
    )

    log_medical_access(doc, uploaded_by, MedicalAccessAction.VIEW_SCAN, ip_address=ip_address, notes="Initial document upload.")

    if auto_run_ocr:
        run_ocr_for_document(doc, ip_address=ip_address)

    return doc


@transaction.atomic
def run_ocr_for_document(document: MedicalDocument, provider=None, ip_address=None) -> MedicalDocument:
    """
    Executes provider-independent handwriting OCR and updates structured fields.
    Strict accuracy: never guesses unreadable words; populates [Unclear] with field confidence.
    """
    provider = provider or get_ocr_provider()
    document.ocr_status = OCRProcessingStatus.PROCESSING
    document.ocr_provider = getattr(provider, 'provider_name', "AttendSync OCR")
    document.save()

    try:
        mime = "application/pdf" if document.is_pdf else "image/jpeg"
        result = provider.process_document(document.original_file.path, mime_type=mime)

        if not result.is_success:
            document.ocr_status = OCRProcessingStatus.FAILED
            document.ocr_error_message = result.error_message
            document.save()
            return document

        # Populate structured fields
        document.raw_extracted_text = result.raw_text
        document.ocr_confidence = round(result.overall_confidence, 2)
        document.has_unclear_tokens = result.has_unclear_tokens
        document.ocr_processed_at = timezone.now()

        document.patient_name = result.patient_name
        document.patient_name_confidence = round(result.patient_name_confidence, 2) if result.patient_name_confidence else None
        document.document_date = result.document_date
        document.doctor_name = result.doctor_name
        document.doctor_name_confidence = round(result.doctor_name_confidence, 2) if result.doctor_name_confidence else None
        document.hospital_or_clinic = result.hospital_or_clinic
        document.hospital_confidence = round(result.hospital_confidence, 2) if result.hospital_confidence else None
        document.diagnosis_wording = result.diagnosis_wording
        document.recommended_rest_start = result.recommended_rest_start
        document.recommended_rest_end = result.recommended_rest_end
        document.admission_date = result.admission_date
        document.discharge_date = result.discharge_date
        document.medications_wording = result.medications_wording
        document.signature_stamp_detected = result.signature_stamp_detected

        # Low confidence check
        if document.ocr_confidence < 75.0 or document.has_unclear_tokens:
            document.ocr_status = OCRProcessingStatus.LOW_CONFIDENCE
        else:
            document.ocr_status = OCRProcessingStatus.COMPLETED

        document.save()

        # Generate transcription PDF
        pdf_file = generate_medical_transcription_pdf(document)
        document.transcription_pdf.save(pdf_file.name, pdf_file, save=False)
        document.transcription_pdf_generated_at = timezone.now()
        document.save()

        log_medical_access(document, document.uploaded_by, MedicalAccessAction.VIEW_TRANSCRIPTION, ip_address=ip_address, notes="OCR processing completed.")

    except Exception as e:
        document.ocr_status = OCRProcessingStatus.FAILED
        document.ocr_error_message = f"Processing error: {str(e)}"
        document.save()

    return document


@transaction.atomic
def save_reviewer_corrections(
    document: MedicalDocument,
    reviewer_user,
    corrections_dict: dict,
    final_text: str = "",
    notes: str = "",
    ip_address=None
) -> MedicalDocument:
    """
    Saves human corrections from the side-by-side review interface.
    Preserves raw OCR while saving human overrides.
    """
    document.reviewer_corrections = corrections_dict
    if final_text:
        document.final_transcription_text = final_text

    # Apply field-level overrides if specified in corrections
    if 'patient_name' in corrections_dict:
        document.patient_name = corrections_dict['patient_name']
    if 'doctor_name' in corrections_dict:
        document.doctor_name = corrections_dict['doctor_name']
    if 'hospital_or_clinic' in corrections_dict:
        document.hospital_or_clinic = corrections_dict['hospital_or_clinic']
    if 'diagnosis_wording' in corrections_dict:
        document.diagnosis_wording = corrections_dict['diagnosis_wording']

    document.save()

    # Regenerate transcription PDF with human corrections
    pdf_file = generate_medical_transcription_pdf(document)
    document.transcription_pdf.save(pdf_file.name, pdf_file, save=False)
    document.transcription_pdf_generated_at = timezone.now()
    document.save()

    log_medical_access(document, reviewer_user, MedicalAccessAction.EDIT_CORRECTION, ip_address=ip_address, notes=notes or "Reviewer updated transcription fields.")
    return document


@transaction.atomic
def verify_medical_document(
    document: MedicalDocument,
    reviewer_user,
    status: str,
    notes: str = "",
    ip_address=None
) -> MedicalDocument:
    """
    Records human verification decision on the medical document.
    AI never automatically approves or rejects!
    """
    document.human_verification_status = status
    document.verified_by = reviewer_user
    document.verified_at = timezone.now()
    document.verification_notes = notes
    document.save()

    # Re-generate transcription PDF with updated verification status
    pdf_file = generate_medical_transcription_pdf(document)
    document.transcription_pdf.save(pdf_file.name, pdf_file, save=False)
    document.transcription_pdf_generated_at = timezone.now()
    document.save()

    action = MedicalAccessAction.VERIFY_DOCUMENT if status == HumanVerificationStatus.VERIFIED else MedicalAccessAction.REJECT_DOCUMENT
    log_medical_access(document, reviewer_user, action, ip_address=ip_address, notes=notes)

    # Log to BenefitTicket timeline
    TicketTimeline.objects.create(
        ticket=document.ticket,
        actor=reviewer_user,
        action=f"Medical Document {document.document_id}: {document.get_human_verification_status_display()}",
        previous_status=document.ticket.status,
        new_status=document.ticket.status,
        notes=f"Reviewer remarks: {notes}" if notes else "Evidence reviewed."
    )

    return document
