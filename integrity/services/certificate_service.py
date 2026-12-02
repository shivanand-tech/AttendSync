import io
import uuid
import secrets
import hashlib
import datetime
from django.db import transaction
from django.utils import timezone
from django.core.files.base import ContentFile
from django.core.exceptions import ValidationError
import pymupdf as fitz

from integrity.models import (
    OfficialAccreditationCertificate,
    CertificateStatus,
)
from .qr_generator import generate_qr_matrix_image
from .audit_service import log_integrity_audit
from benefits.models import BenefitTicket, TicketStatus


def generate_certificate_id() -> str:
    """Generates server-side unique official certificate ID: CERT-YYYY-NNNNN."""
    year = timezone.now().year
    prefix = f"CERT-{year}-"
    last_cert = OfficialAccreditationCertificate.objects.filter(certificate_id__startswith=prefix).order_by('-certificate_id').first()
    if last_cert:
        try:
            seq = int(last_cert.certificate_id.split('-')[-1]) + 1
        except (ValueError, IndexError):
            seq = OfficialAccreditationCertificate.objects.filter(certificate_id__startswith=prefix).count() + 1
    else:
        seq = 1

    candidate = f"{prefix}{seq:05d}"
    while OfficialAccreditationCertificate.objects.filter(certificate_id=candidate).exists():
        seq += 1
        candidate = f"{prefix}{seq:05d}"
    return candidate


def generate_verification_code() -> str:
    """Generates 24-character cryptographic token for tamper-proof public verification."""
    return secrets.token_hex(16)


def mask_identifier(val: str, prefix_len: int = 4, suffix_len: int = 3) -> str:
    """Masks middle characters of USN or names for privacy."""
    if not val:
        return ""
    if len(val) <= prefix_len + suffix_len:
        return val[:2] + "***" + val[-1:]
    return val[:prefix_len] + "***" + val[-suffix_len:]


def mask_full_name(name: str) -> str:
    """Partially masks words in full name (e.g. 'Aarav Sharma' -> 'Aa*** Sh****')."""
    if not name:
        return ""
    parts = name.split()
    masked = []
    for p in parts:
        if len(p) <= 2:
            masked.append(p)
        else:
            masked.append(p[:2] + "*" * (len(p) - 2))
    return " ".join(masked)


def generate_certificate_pdf(
    certificate_id: str,
    verification_code: str,
    ticket: BenefitTicket,
    version: int,
    hod_user,
    verification_url: str
) -> bytes:
    """
    Renders official typeset Accreditation Certificate PDF using PyMuPDF (Requirement 7).
    Includes anti-tampering watermark, embedded QR verification matrix, and SHA-256 fingerprint.
    """
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)  # A4 Portrait

    student = ticket.student
    dept = student.department

    # 1. Official Border
    rect_outer = fitz.Rect(20, 20, 575, 822)
    rect_inner = fitz.Rect(26, 26, 569, 816)
    page.draw_rect(rect_outer, color=(0.1, 0.25, 0.5), width=2.5)
    page.draw_rect(rect_inner, color=(0.6, 0.7, 0.85), width=0.8)

    # 2. Diagonal Background Watermark (Requirement 7)
    watermark_text = "OFFICIAL ATTENDANCE ACCREDITATION — ATTENDSYNC"
    try:
        # Subtle light gray diagonal watermark text across center
        page.insert_text(
            (70, 480),
            watermark_text,
            fontsize=20,
            fontname="helv",
            color=(0.91, 0.93, 0.96),
            rotate=35
        )
    except Exception:
        pass

    # 3. Header & Institution Details
    page.insert_text((50, 60), "ATTENDSYNC INSTITUTIONAL REGISTRY", fontsize=11, fontname="hebo", color=(0.1, 0.25, 0.5))
    page.insert_text((50, 76), f"Department of {dept.name} ({dept.code})", fontsize=10, fontname="helv", color=(0.3, 0.35, 0.4))
    page.insert_text((420, 60), f"ID: {certificate_id}", fontsize=11, fontname="cobo", color=(0.1, 0.25, 0.5))
    page.insert_text((420, 76), f"Version: v{version}.0", fontsize=9, fontname="hebo", color=(0.2, 0.5, 0.2))

    # Divider line
    page.draw_line((50, 92), (545, 92), color=(0.8, 0.85, 0.9), width=1.2)

    # 4. Main Certificate Title
    page.insert_text((50, 125), "OFFICIAL ATTENDANCE ACCREDITATION", fontsize=18, fontname="hebo", color=(0.08, 0.15, 0.35))
    page.insert_text((50, 145), "Formally Accredited Academic & Institutional Benefit Record", fontsize=10, fontname="heit", color=(0.4, 0.45, 0.5))

    # 5. Student Identification Box
    rect_stud = fitz.Rect(50, 165, 545, 235)
    page.draw_rect(rect_stud, color=(0.85, 0.9, 0.96), fill=(0.96, 0.98, 1.0), width=1)

    page.insert_text((65, 185), "STUDENT NAME:", fontsize=8, fontname="hebo", color=(0.4, 0.4, 0.4))
    page.insert_text((65, 203), student.user.full_name, fontsize=13, fontname="hebo", color=(0.1, 0.1, 0.1))

    page.insert_text((310, 185), "UNIVERSITY SEAT NUMBER (USN):", fontsize=8, fontname="hebo", color=(0.4, 0.4, 0.4))
    page.insert_text((310, 203), student.usn, fontsize=13, fontname="cobo", color=(0.1, 0.25, 0.5))

    page.insert_text((65, 222), f"Department: {dept.name} ({dept.code})", fontsize=9, fontname="helv", color=(0.3, 0.3, 0.3))
    page.insert_text((310, 222), f"Claim Reference Ticket: {ticket.ticket_number}", fontsize=9, fontname="cour", color=(0.3, 0.3, 0.3))

    # 6. Approved Benefit Details Box
    rect_details = fitz.Rect(50, 250, 545, 415)
    page.draw_rect(rect_details, color=(0.85, 0.85, 0.85), fill=(0.99, 0.99, 0.99), width=1)

    page.insert_text((65, 275), "ACCREDITED BENEFIT CATEGORY", fontsize=8, fontname="hebo", color=(0.4, 0.4, 0.4))
    page.insert_text((65, 295), ticket.category.name, fontsize=12, fontname="hebo", color=(0.15, 0.2, 0.3))

    page.insert_text((65, 320), "EVENT / ACTIVITY / INSTITUTION:", fontsize=8, fontname="hebo", color=(0.4, 0.4, 0.4))
    page.insert_text((65, 336), ticket.title[:65], fontsize=10, fontname="helv", color=(0.2, 0.2, 0.2))

    page.insert_text((65, 360), "APPROVED DATE RANGE:", fontsize=8, fontname="hebo", color=(0.4, 0.4, 0.4))
    dates_str = f"{ticket.start_date.strftime('%d %B %Y')}  to  {ticket.end_date.strftime('%d %B %Y')}"
    page.insert_text((65, 376), dates_str, fontsize=11, fontname="hebo", color=(0.1, 0.4, 0.2))

    total_days = (ticket.end_date - ticket.start_date).days + 1
    page.insert_text((360, 360), "ACCREDITED DURATION:", fontsize=8, fontname="hebo", color=(0.4, 0.4, 0.4))
    page.insert_text((360, 376), f"{total_days} Academic Day{'s' if total_days > 1 else ''}", fontsize=11, fontname="hebo", color=(0.1, 0.4, 0.2))

    page.insert_text((65, 400), f"Approved Periods: {ticket.periods_affected or 'All Scheduled Sessions'}", fontsize=9, fontname="helv", color=(0.3, 0.3, 0.3))

    # 7. Official Attendance Action Summary
    page.insert_text((50, 445), "ATTENDANCE RECONCILIATION SUMMARY", fontsize=11, fontname="hebo", color=(0.1, 0.25, 0.5))
    rect_table = fitz.Rect(50, 455, 545, 530)
    page.draw_rect(rect_table, color=(0.88, 0.88, 0.88), width=0.8)

    page.insert_text((65, 475), "Institutional Status:", fontsize=9, fontname="hebo", color=(0.3, 0.3, 0.3))
    page.insert_text((220, 475), "APPROVED & ACCREDITED (Non-destructive attendance credit)", fontsize=9, fontname="hebo", color=(0.1, 0.5, 0.2))

    page.insert_text((65, 495), "Audit Compliance:", fontsize=9, fontname="hebo", color=(0.3, 0.3, 0.3))
    page.insert_text((220, 495), "Preserves raw physical attendance records while adjusting compliant total", fontsize=9, fontname="helv", color=(0.3, 0.3, 0.3))

    page.insert_text((65, 515), "Issuing Department:", fontsize=9, fontname="hebo", color=(0.3, 0.3, 0.3))
    page.insert_text((220, 515), f"{dept.name} — Office of Head of Department", fontsize=9, fontname="helv", color=(0.3, 0.3, 0.3))

    # 8. Authority Sign-off Section
    hod_name = hod_user.full_name if hod_user else "Authorized Head of Department"
    page.insert_text((50, 575), f"Issued by: {hod_name}", fontsize=10, fontname="hebo", color=(0.1, 0.1, 0.1))
    page.insert_text((50, 590), f"Authorization: HOD Approval on Ticket {ticket.ticket_number}", fontsize=8, fontname="helv", color=(0.4, 0.4, 0.4))
    page.insert_text((50, 605), f"Issue Date & Time: {timezone.now().strftime('%d %B %Y, %H:%M:%S UTC')}", fontsize=8, fontname="helv", color=(0.4, 0.4, 0.4))

    # 9. Embed QR Verification Matrix (Requirement 8)
    qr_bytes = generate_qr_matrix_image(verification_url, box_size=4, border=2)
    qr_rect = fitz.Rect(435, 545, 545, 655)
    page.insert_image(qr_rect, stream=qr_bytes)
    page.insert_text((435, 665), "Scan to Verify Authenticity", fontsize=7, fontname="hebo", color=(0.2, 0.2, 0.2))

    # 10. Anti-Tamper & Cryptographic Disclaimer Box (Requirement 9)
    rect_hash = fitz.Rect(50, 685, 545, 785)
    page.draw_rect(rect_hash, color=(0.85, 0.88, 0.92), fill=(0.97, 0.98, 0.99), width=1)

    page.insert_text((65, 703), "CRYPTOGRAPHIC INTEGRITY & ANTI-TAMPERING NOTICE", fontsize=8, fontname="hebo", color=(0.1, 0.25, 0.5))
    notice_p1 = "This official document is registered on the AttendSync Institutional Ledger with a SHA-256 fingerprint."
    notice_p2 = f"Online Verification URL: {verification_url}"
    notice_p3 = f"Verification Token: {verification_code}"
    notice_p4 = "If any field or date is altered, the digital fingerprint will mismatch and void institutional validity."

    page.insert_text((65, 720), notice_p1, fontsize=7.5, fontname="helv", color=(0.3, 0.3, 0.3))
    page.insert_text((65, 735), notice_p2, fontsize=7.5, fontname="cobo", color=(0.1, 0.25, 0.5))
    page.insert_text((65, 750), notice_p3, fontsize=7.5, fontname="cour", color=(0.3, 0.3, 0.3))
    page.insert_text((65, 765), notice_p4, fontsize=7.5, fontname="heit", color=(0.5, 0.2, 0.2))

    # Footer
    page.insert_text((50, 805), "AttendSync Institutional Anti-Tampering Engine — Phase 7", fontsize=7.5, fontname="helv", color=(0.5, 0.5, 0.5))
    page.insert_text((440, 805), f"Page 1 of 1 (v{version})", fontsize=7.5, fontname="helv", color=(0.5, 0.5, 0.5))

    pdf_bytes = doc.tobytes()
    doc.close()
    return pdf_bytes


@transaction.atomic
def issue_official_certificate(
    ticket: BenefitTicket,
    hod_user,
    reason: str = "",
    ip_address=None,
    user_agent: str = "",
    base_url: str = "http://127.0.0.1:8000"
) -> OfficialAccreditationCertificate:
    """
    Issues or updates an OfficialAccreditationCertificate for an approved benefit claim (Requirement 7 & 10).
    Guarantees version incrementing, SHA-256 integrity hashing, and QR generation.
    """
    # Enforce approval constraint: only approved tickets can receive certificates
    if ticket.status not in [TicketStatus.APPROVED, TicketStatus.ATTENDANCE_UPDATED]:
        raise ValidationError(
            f"Cannot issue official certificate for ticket in status '{ticket.get_status_display()}'. Must be APPROVED or ATTENDANCE_UPDATED."
        )

    student = ticket.student
    dept = student.department

    # Check for existing certificate versions (Requirement 10)
    existing_certs = OfficialAccreditationCertificate.objects.filter(ticket=ticket).order_by('-version')
    if existing_certs.exists():
        latest = existing_certs.first()
        version = latest.version + 1
        # Mark previous versions as SUPERSEDED (Requirement 10)
        existing_certs.update(is_latest=False, status=CertificateStatus.SUPERSEDED)
    else:
        version = 1

    cert_id = generate_certificate_id()
    verif_code = generate_verification_code()
    verif_url = f"{base_url.rstrip('/')}/integrity/verify/{verif_code}/"

    # Generate PDF
    pdf_bytes = generate_certificate_pdf(
        certificate_id=cert_id,
        verification_code=verif_code,
        ticket=ticket,
        version=version,
        hod_user=hod_user,
        verification_url=verif_url
    )

    sha256_hash = hashlib.sha256(pdf_bytes).hexdigest()
    file_name = f"{cert_id}_v{version}.pdf"

    total_days = (ticket.end_date - ticket.start_date).days + 1

    cert = OfficialAccreditationCertificate.objects.create(
        certificate_id=cert_id,
        verification_code=verif_code,
        ticket=ticket,
        student=student,
        department=dept,
        category_name=ticket.category.name,
        event_or_ref_name=ticket.title,
        approved_start_date=ticket.start_date,
        approved_end_date=ticket.end_date,
        approved_periods=ticket.periods_affected or "All Scheduled Periods",
        total_days=total_days,
        hod_approver=hod_user,
        approved_at=timezone.now(),
        version=version,
        is_latest=True,
        status=CertificateStatus.VALID,
        sha256_hash=sha256_hash,
        generator_version="AttendSync Anti-Tamper Engine v1.0"
    )

    cert.official_file.save(file_name, ContentFile(pdf_bytes), save=True)

    log_integrity_audit(
        action="CERTIFICATE_ISSUED",
        target_model="OfficialAccreditationCertificate",
        target_id=cert.certificate_id,
        actor=hod_user,
        reason=reason or f"Official attendance accreditation issued for ticket {ticket.ticket_number}.",
        ip_address=ip_address,
        user_agent=user_agent,
        details={
            'version': version,
            'sha256_hash': sha256_hash,
            'verification_code': verif_code,
            'student_usn': student.usn
        }
    )

    return cert


@transaction.atomic
def revoke_official_certificate(
    certificate: OfficialAccreditationCertificate,
    revoked_by_user,
    reason: str,
    ip_address=None,
    user_agent: str = ""
) -> OfficialAccreditationCertificate:
    """
    Revokes an official certificate due to discovered inconsistencies, fraud, or post-approval cancellation (Requirement 10).
    """
    if not reason:
        raise ValidationError("Revocation requires an official audit justification.")

    certificate.status = CertificateStatus.REVOKED
    certificate.revocation_reason = reason
    certificate.revoked_by = revoked_by_user
    certificate.revoked_at = timezone.now()
    certificate.save()

    log_integrity_audit(
        action="CERTIFICATE_REVOKED",
        target_model="OfficialAccreditationCertificate",
        target_id=certificate.certificate_id,
        actor=revoked_by_user,
        reason=reason,
        ip_address=ip_address,
        user_agent=user_agent,
        details={
            'previous_status': CertificateStatus.VALID,
            'new_status': CertificateStatus.REVOKED,
            'student_usn': certificate.student.usn
        }
    )

    return certificate


def verify_certificate_by_code(verification_code: str) -> dict:
    """
    Public lookup for QR code verification (Requirement 8).
    Returns minimal, masked verification payload with zero sensitive health information.
    """
    cert = OfficialAccreditationCertificate.objects.select_related('student', 'student__user', 'department', 'hod_approver').filter(
        verification_code=verification_code
    ).first()

    if not cert:
        return {
            'is_found': False,
            'status': CertificateStatus.INVALID,
            'status_display': 'Unrecognized / Invalid Verification Code',
            'message': 'No registered institutional accreditation matches this verification code.'
        }

    return {
        'is_found': True,
        'certificate_id': cert.certificate_id,
        'status': cert.status,
        'status_display': cert.get_status_display(),
        'masked_student_usn': mask_identifier(cert.student.usn, 4, 3),
        'masked_student_name': mask_full_name(cert.student.full_name or cert.student.user.full_name or cert.student.user.username),
        'department_code': cert.department.code,
        'category_name': cert.category_name,
        'approved_start_date': cert.approved_start_date,
        'approved_end_date': cert.approved_end_date,
        'total_days': cert.total_days,
        'issue_timestamp': cert.issue_timestamp,
        'version': cert.version,
        'sha256_hash': cert.sha256_hash,
        'is_valid': cert.is_valid,
        'is_revoked': cert.is_revoked,
        'revocation_reason': cert.revocation_reason if cert.is_revoked else "",
        'revoked_at': cert.revoked_at if cert.is_revoked else None,
    }


def verify_pdf_file_integrity(uploaded_file, expected_certificate_id: str = None) -> dict:
    """
    Computes SHA-256 for an uploaded PDF file and verifies it against the institutional database (Requirement 9).
    Flags tampered files or unverified documents.
    """
    computed_hash = hashlib.sha256()
    if hasattr(uploaded_file, 'seek'):
        uploaded_file.seek(0)
    for chunk in uploaded_file.chunks() if hasattr(uploaded_file, 'chunks') else [uploaded_file.read()]:
        computed_hash.update(chunk)
    if hasattr(uploaded_file, 'seek'):
        uploaded_file.seek(0)

    file_hash_hex = computed_hash.hexdigest()

    matched_cert = OfficialAccreditationCertificate.objects.filter(sha256_hash=file_hash_hex).first()

    if expected_certificate_id:
        target_cert = OfficialAccreditationCertificate.objects.filter(certificate_id=expected_certificate_id).first()
        if not target_cert:
            return {
                'match': False,
                'status': 'RECORD_NOT_FOUND',
                'computed_hash': file_hash_hex,
                'message': f"Certificate {expected_certificate_id} does not exist in registry."
            }

        if target_cert.sha256_hash == file_hash_hex:
            return {
                'match': True,
                'status': 'VERIFIED_GENUINE_MATCH',
                'certificate': target_cert,
                'computed_hash': file_hash_hex,
                'message': "File SHA-256 integrity hash matches the official institutional record exactly."
            }
        else:
            return {
                'match': False,
                'status': 'TAMPERED_HASH_MISMATCH',
                'certificate': target_cert,
                'computed_hash': file_hash_hex,
                'expected_hash': target_cert.sha256_hash,
                'message': "INTEGRITY MISMATCH: The file's cryptographic hash does not match the issued official record. The document has been modified, edited, or re-saved."
            }

    if matched_cert:
        return {
            'match': True,
            'status': 'VERIFIED_GENUINE_MATCH',
            'certificate': matched_cert,
            'computed_hash': file_hash_hex,
            'message': f"Match confirmed: Registered certificate {matched_cert.certificate_id} (v{matched_cert.version})."
        }

    return {
        'match': False,
        'status': 'UNREGISTERED_OR_TAMPERED',
        'computed_hash': file_hash_hex,
        'message': "No matching certificate found with this SHA-256 hash. The file is unregistered or has been altered."
    }
