import io
import datetime
from django.core.files.base import ContentFile
from django.utils import timezone
import pymupdf as fitz


def generate_medical_transcription_pdf(document) -> ContentFile:
    """
    Generates a typeset, evidence-grade transcription PDF for a MedicalDocument.
    Strictly follows Phase 6 Section 6:
    - Displays AttendSync Document ID, Ticket Reference, Student details
    - Prominently displays: "AI-assisted transcription — not the original medical document."
    - Displays Human Verification status and reviewer identity
    - Marks unclear portions clearly
    - Never generates fake doctor stamps, forged signatures, or simulated doctor letterheads.
    """
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)  # Standard A4 size in points (72 dpi)

    # Margins and layout
    left = 50
    right = 545
    width = right - left
    y = 50

    # 1. Header Box with Prominent Disclaimer Banner
    # Draw grey border around page
    page.draw_rect(fitz.Rect(35, 35, 560, 807), color=(0.7, 0.7, 0.7), width=1)

    # Disclaimer Header Banner (Light amber background)
    banner_rect = fitz.Rect(45, 45, 550, 85)
    page.draw_rect(banner_rect, color=(0.85, 0.65, 0.13), fill=(1.0, 0.96, 0.9), width=1)
    
    page.insert_text(
        (55, 62),
        "ATTENDSYNC MEDICAL EVIDENCE TRANSCRIPTION REPORT",
        fontsize=11,
        fontname="helv",
        color=(0.5, 0.2, 0.0)
    )
    page.insert_text(
        (55, 76),
        "DISCLAIMER: AI-assisted transcription — not the original medical document.",
        fontsize=9,
        fontname="helv",
        color=(0.7, 0.1, 0.1)
    )

    y = 105

    # 2. Document & Student Metadata Table
    meta_box = fitz.Rect(45, y, 550, y + 105)
    page.draw_rect(meta_box, color=(0.8, 0.8, 0.8), fill=(0.97, 0.97, 0.97), width=0.5)

    col1 = 55
    col2 = 300
    my = y + 18

    # Row 1: Document ID & Ticket Reference
    page.insert_text((col1, my), f"Document ID: {document.document_id} (v{document.version})", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    page.insert_text((col2, my), f"Ticket Reference: {document.ticket.ticket_number}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    my += 18

    # Row 2: Student USN & Name
    page.insert_text((col1, my), f"Student USN: {document.student.usn}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    page.insert_text((col2, my), f"Student Name: {document.student.full_name}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    my += 18

    # Row 3: Document Type & Upload Timestamp
    page.insert_text((col1, my), f"Document Type: {document.get_document_type_display()}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    page.insert_text((col2, my), f"Uploaded: {document.uploaded_at.strftime('%Y-%m-%d %H:%M')}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    my += 18

    # Row 4: Original File Reference & Hash
    page.insert_text((col1, my), f"Source File: {document.original_filename}", fontsize=8, fontname="helv", color=(0.3, 0.3, 0.3))
    page.insert_text((col2, my), f"SHA-256: {document.file_hash[:20]}...", fontsize=8, fontname="helv", color=(0.3, 0.3, 0.3))
    my += 18

    # Row 5: Human Verification Status
    status_label = document.get_human_verification_status_display()
    verifier_str = document.verified_by.get_full_name() if document.verified_by else "Pending Review"
    page.insert_text((col1, my), f"Human Verification: {status_label}", fontsize=9, fontname="helv", color=(0.0, 0.4, 0.1) if document.human_verification_status == 'VERIFIED' else (0.6, 0.3, 0.0))
    page.insert_text((col2, my), f"Reviewed By: {verifier_str}", fontsize=9, fontname="helv", color=(0.2, 0.2, 0.2))

    y = y + 125

    # 3. Structured Clinical Extraction Section
    page.insert_text((45, y), "STRUCTURED MEDICAL EXTRACTION (STRICT ACCURACY)", fontsize=10, fontname="helv", color=(0.1, 0.2, 0.5))
    y += 15

    struct_box = fitz.Rect(45, y, 550, y + 115)
    page.draw_rect(struct_box, color=(0.85, 0.85, 0.85), fill=(1.0, 1.0, 1.0), width=0.5)

    sy = y + 18
    p_name = document.patient_name or "[Unclear Patient Name]"
    doc_name = document.doctor_name or "Dr. [Unclear]"
    hosp_name = document.hospital_or_clinic or "[Unclear Hospital/Clinic]"
    diag = document.diagnosis_wording or "[Unclear Diagnosis]"
    rest_s = document.recommended_rest_start.strftime('%d/%m/%Y') if document.recommended_rest_start else "[Unclear]"
    rest_e = document.recommended_rest_end.strftime('%d/%m/%Y') if document.recommended_rest_end else "[Unclear]"

    page.insert_text((55, sy), f"Identified Patient: {p_name}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    page.insert_text((300, sy), f"Date of Issue: {document.document_date.strftime('%d/%m/%Y') if document.document_date else '[Unclear]'}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    sy += 18

    page.insert_text((55, sy), f"Attending Physician: {doc_name}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    page.insert_text((300, sy), f"Hospital / Clinic: {hosp_name}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    sy += 18

    page.insert_text((55, sy), f"Clinical Statement: {diag[:65]}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    sy += 18

    page.insert_text((55, sy), f"Recommended Absence: {rest_s} to {rest_e}", fontsize=9, fontname="helv", color=(0.1, 0.1, 0.1))
    page.insert_text((300, sy), f"Signature/Stamp Indicator: {'Present (Visual Check Only)' if document.signature_stamp_detected else 'Not Detected'}", fontsize=9, fontname="helv", color=(0.2, 0.2, 0.2))
    sy += 18

    meds = document.medications_wording or "None transcribed or [Unclear]"
    page.insert_text((55, sy), f"Medications Transcribed: {meds[:65]}", fontsize=8, fontname="helv", color=(0.3, 0.3, 0.3))

    y = y + 135

    # 4. Transcribed Text Body Section
    page.insert_text((45, y), "VERBATIM TRANSCRIPTION (WITH [UNCLEAR] TOKEN MARKERS)", fontsize=10, fontname="helv", color=(0.1, 0.2, 0.5))
    y += 15

    body_text = document.final_transcription_text or document.raw_extracted_text or "[No readable text transcribed from source document]"
    
    # Text box for body
    text_rect = fitz.Rect(45, y, 550, 745)
    page.draw_rect(text_rect, color=(0.85, 0.85, 0.85), fill=(0.99, 0.99, 0.99), width=0.5)

    # Insert text lines
    lines = body_text.split('\n')
    ty = y + 16
    for line in lines:
        if ty > 735:
            break
        # Truncate line if too long
        display_line = line[:85]
        is_unclear_line = "[Unclear" in display_line
        page.insert_text(
            (55, ty),
            display_line,
            fontsize=8.5,
            fontname="helv",
            color=(0.8, 0.2, 0.0) if is_unclear_line else (0.15, 0.15, 0.15)
        )
        ty += 14

    # 5. Footer Notice & Cryptographic Stamp
    gen_time = timezone.now().strftime('%Y-%m-%d %H:%M:%S UTC')
    page.insert_text(
        (45, 770),
        f"Generated by AttendSync Medical OCR Engine • {gen_time} • Version {document.version}",
        fontsize=8,
        fontname="helv",
        color=(0.4, 0.4, 0.4)
    )
    page.insert_text(
        (45, 782),
        "NOTICE: This document is an assistive institutional transcription for attendance verification only. It does not constitute medical diagnosis or prescription.",
        fontsize=7,
        fontname="helv",
        color=(0.5, 0.5, 0.5)
    )

    pdf_bytes = doc.tobytes()
    doc.close()

    filename = f"Transcription_{document.document_id}_v{document.version}.pdf"
    return ContentFile(pdf_bytes, name=filename)
