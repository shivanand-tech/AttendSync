import io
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
from benefits.models import BenefitTicket, TicketStatus
from .models import (
    DocumentAnomalyReport,
    OfficialAccreditationCertificate,
    RiskVerificationStatus,
    HumanReviewOutcome,
    CertificateStatus,
)
from .forms import (
    HumanAnomalyReviewForm,
    RevokeCertificateForm,
    DocumentHashCheckForm,
)
from .services.verification_engine import (
    analyze_document_integrity,
    record_human_anomaly_review,
)
from .services.certificate_service import (
    issue_official_certificate,
    revoke_official_certificate,
    verify_certificate_by_code,
    verify_pdf_file_integrity,
)
from .services.audit_service import log_integrity_audit


def check_integrity_access(user, ticket: BenefitTicket, for_review: bool = False):
    """
    Role-based access check for document integrity reports and reviews:
    - Event Coordinators: Forbidden (403).
    - Students: View-only access to reports on their own tickets. Cannot submit human reviews.
    - Assigned Lecturer / Lecturer in same department: Full review access.
    - HOD in student department: Full review access.
    - Admin: Full access.
    """
    if not user.is_authenticated:
        return False, "Authentication required."

    if getattr(user, 'role', None) == UserRole.EVENT_COORDINATOR:
        return False, "Event Coordinators are not authorized to access document fraud and anti-tamper controls."

    if getattr(user, 'is_superuser', False) or getattr(user, 'role', None) == UserRole.ADMIN:
        return True, ""

    if getattr(user, 'role', None) == UserRole.STUDENT:
        if for_review:
            return False, "Students cannot submit fraud review decisions or clear anomalies."
        student_profile = getattr(user, 'student_profile', None)
        if student_profile and ticket.student_id == student_profile.id:
            return True, ""
        return False, "Access denied. You can only view integrity reports for your own tickets."

    if is_hod_equivalent(user):
        if user.department == ticket.student.department:
            return True, ""
        return False, "HOD can only review tickets within their department."

    if getattr(user, 'role', None) == UserRole.LECTURER:
        if ticket.assigned_lecturer_id == user.id or user.department == ticket.student.department:
            return True, ""
        return False, "Lecturer is not assigned to this student's ticket or department."

    return False, "Unauthorized access."


@login_required
def anomaly_report_detail_view(request, report_id):
    """
    Interactive Anomaly Review Desk (Requirement 6).
    Displays metadata extraction, detected signals, severity breakdown,
    and review decision form for authorized staff.
    """
    try:
        val = uuid.UUID(str(report_id))
        report = get_object_or_404(DocumentAnomalyReport.objects.select_related('ticket', 'ticket__student', 'ticket__student__user', 'reviewed_by'), id=val)
    except (ValueError, AttributeError):
        report = get_object_or_404(DocumentAnomalyReport.objects.select_related('ticket', 'ticket__student', 'ticket__student__user', 'reviewed_by'), report_id=report_id)

    allowed, reason = check_integrity_access(request.user, report.ticket, for_review=False)
    if not allowed:
        raise PermissionDenied(reason)

    can_review = (request.user.role in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN] or request.user.is_superuser)

    review_form = None
    if can_review:
        review_form = HumanAnomalyReviewForm(initial={
            'human_outcome': report.human_outcome if report.human_outcome != HumanReviewOutcome.PENDING else HumanReviewOutcome.CLEARED,
            'escalate_to_hod': report.escalated_to_hod,
            'review_notes': report.review_notes
        })

    ip_address = get_client_ip(request)
    log_integrity_audit(
        action="ANOMALY_REPORT_VIEWED",
        target_model="DocumentAnomalyReport",
        target_id=report.report_id,
        actor=request.user,
        reason="Viewed anomaly report.",
        ip_address=ip_address,
        user_agent=request.META.get('HTTP_USER_AGENT', ''),
        details={'status': report.status}
    )

    return render(request, 'integrity/anomaly_report_detail.html', {
        'report': report,
        'ticket': report.ticket,
        'can_review': can_review,
        'review_form': review_form,
    })


@login_required
@require_POST
def submit_human_review_view(request, report_id):
    """
    Submits authorized human evaluation on flagged anomalies (Requirement 6).
    Staff only.
    """
    try:
        val = uuid.UUID(str(report_id))
        report = get_object_or_404(DocumentAnomalyReport.objects.select_related('ticket', 'ticket__student'), id=val)
    except (ValueError, AttributeError):
        report = get_object_or_404(DocumentAnomalyReport.objects.select_related('ticket', 'ticket__student'), report_id=report_id)

    allowed, reason = check_integrity_access(request.user, report.ticket, for_review=True)
    if not allowed:
        raise PermissionDenied(reason)

    form = HumanAnomalyReviewForm(request.POST)
    if form.is_valid():
        outcome = form.cleaned_data['human_outcome']
        escalate = form.cleaned_data['escalate_to_hod']
        notes = form.cleaned_data['review_notes']
        ip_address = get_client_ip(request)

        record_human_anomaly_review(
            report=report,
            reviewer_user=request.user,
            outcome=outcome,
            notes=notes,
            escalate_to_hod=escalate,
            ip_address=ip_address,
            user_agent=request.META.get('HTTP_USER_AGENT', '')
        )
        messages.success(request, f"Review decision recorded for {report.report_id}. Status: {report.get_status_display()}.")
    else:
        messages.error(request, "Failed to record review. Mandatory review remarks are required.")

    return redirect('integrity:anomaly_report_detail', report_id=report.report_id)


@login_required
@require_POST
def trigger_anomaly_scan_view(request, ticket_id):
    """
    Triggers on-demand multi-layered anomaly scan for ticket documents.
    """
    ticket = get_object_or_404(BenefitTicket.objects.select_related('student'), id=ticket_id)
    allowed, reason = check_integrity_access(request.user, ticket, for_review=False)
    if not allowed:
        raise PermissionDenied(reason)

    ip_address = get_client_ip(request)
    doc_count = 0

    # Scan primary ticket documents
    for doc in ticket.documents.all():
        if doc.file and doc.file.storage.exists(doc.file.name):
            analyze_document_integrity(
                ticket=ticket,
                file_obj=doc.file,
                document_name=doc.original_filename,
                document_source="Ticket Primary Evidence",
                extracted_text=doc.description or "",
                user=request.user,
                ip_address=ip_address,
                user_agent=request.META.get('HTTP_USER_AGENT', '')
            )
            doc_count += 1

    # Scan medical documents if present
    for mdoc in ticket.medical_documents.all():
        if mdoc.original_file and mdoc.original_file.storage.exists(mdoc.original_file.name):
            fields = {
                'patient_name': mdoc.patient_name,
                'document_date': mdoc.document_date,
                'admission_date': mdoc.admission_date,
                'discharge_date': mdoc.discharge_date,
            }
            analyze_document_integrity(
                ticket=ticket,
                file_obj=mdoc.original_file,
                document_name=mdoc.original_filename,
                document_source="Medical Evidence",
                extracted_text=mdoc.raw_extracted_text,
                extracted_fields=fields,
                user=request.user,
                ip_address=ip_address,
                user_agent=request.META.get('HTTP_USER_AGENT', '')
            )
            doc_count += 1

    messages.info(request, f"Integrity scan completed for {doc_count} document(s).")
    return redirect('benefits:ticket_detail', ticket_id=ticket.id)


@login_required
def issue_certificate_view(request, ticket_id):
    """
    Issues official accreditation certificate for approved benefit claim (Requirement 7).
    HOD or Admin only.
    """
    ticket = get_object_or_404(BenefitTicket.objects.select_related('student', 'student__department'), id=ticket_id)

    # Permission check: HOD of department or Admin
    user = request.user
    is_hod = (is_hod_equivalent(user) and user.department == ticket.student.department)
    is_admin = (user.role == UserRole.ADMIN or user.is_superuser)
    if not (is_hod or is_admin):
        raise PermissionDenied("Only Head of Department (HOD) or Administrator can issue official certificates.")

    if ticket.status not in [TicketStatus.APPROVED, TicketStatus.ATTENDANCE_UPDATED]:
        messages.error(request, "Official certificates can only be issued after HOD approval.")
        return redirect('benefits:ticket_detail', ticket_id=ticket.id)

    ip_address = get_client_ip(request)
    base_url = request.build_absolute_uri('/')

    try:
        cert = issue_official_certificate(
            ticket=ticket,
            hod_user=request.user,
            reason="Official accreditation certificate issued by HOD upon approved attendance credit.",
            ip_address=ip_address,
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
            base_url=base_url
        )
        messages.success(request, f"Official Accreditation Certificate {cert.certificate_id} (v{cert.version}) issued successfully.")
        return redirect('integrity:certificate_detail', certificate_id=cert.certificate_id)
    except ValidationError as e:
        messages.error(request, e.message if hasattr(e, 'message') else str(e))
        return redirect('benefits:ticket_detail', ticket_id=ticket.id)


@login_required
def certificate_detail_view(request, certificate_id):
    """
    Internal detailed view of an issued official certificate, version history, and QR token.
    """
    try:
        val = uuid.UUID(str(certificate_id))
        cert = get_object_or_404(OfficialAccreditationCertificate.objects.select_related('ticket', 'student', 'student__user', 'department', 'hod_approver', 'revoked_by'), id=val)
    except (ValueError, AttributeError):
        cert = get_object_or_404(OfficialAccreditationCertificate.objects.select_related('ticket', 'student', 'student__user', 'department', 'hod_approver', 'revoked_by'), certificate_id=certificate_id)

    # Permission check: Student owner, Lecturer, HOD, Admin
    user = request.user
    is_owner = (user.role == UserRole.STUDENT and hasattr(user, 'student_profile') and cert.student == user.student_profile)
    is_staff = (user.role in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN] or user.is_superuser)
    if not (is_owner or is_staff):
        raise PermissionDenied("You do not have permission to view this official certificate.")

    can_revoke = (user.role in [*HOD_EQUIVALENT_ROLES, UserRole.ADMIN] or user.is_superuser) and cert.is_valid
    revoke_form = RevokeCertificateForm() if can_revoke else None

    # Version history for this ticket
    all_versions = OfficialAccreditationCertificate.objects.filter(ticket=cert.ticket).order_by('-version')

    verification_url = request.build_absolute_uri(f"/integrity/verify/{cert.verification_code}/")

    return render(request, 'integrity/certificate_detail.html', {
        'cert': cert,
        'ticket': cert.ticket,
        'all_versions': all_versions,
        'can_revoke': can_revoke,
        'revoke_form': revoke_form,
        'verification_url': verification_url,
    })


@login_required
def download_certificate_pdf_view(request, certificate_id):
    """
    Streams the official accreditation certificate PDF.
    """
    try:
        val = uuid.UUID(str(certificate_id))
        cert = get_object_or_404(OfficialAccreditationCertificate, id=val)
    except (ValueError, AttributeError):
        cert = get_object_or_404(OfficialAccreditationCertificate, certificate_id=certificate_id)

    # Permission check
    user = request.user
    is_owner = (user.role == UserRole.STUDENT and hasattr(user, 'student_profile') and cert.student == user.student_profile)
    is_staff = (user.role in [UserRole.LECTURER, *HOD_EQUIVALENT_ROLES, UserRole.ADMIN] or user.is_superuser)
    if not (is_owner or is_staff):
        raise PermissionDenied("You do not have permission to download this official certificate.")

    if not cert.official_file or not cert.official_file.storage.exists(cert.official_file.name):
        raise Http404("Official certificate file not found.")

    ip_address = get_client_ip(request)
    log_integrity_audit(
        action="CERTIFICATE_DOWNLOADED",
        target_model="OfficialAccreditationCertificate",
        target_id=cert.certificate_id,
        actor=user,
        reason="Downloaded official certificate PDF.",
        ip_address=ip_address,
        user_agent=request.META.get('HTTP_USER_AGENT', ''),
        details={'version': cert.version, 'status': cert.status}
    )

    response = FileResponse(cert.official_file.open('rb'), content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{cert.certificate_id}_v{cert.version}.pdf"'
    return response


@login_required
@require_POST
def revoke_certificate_view(request, certificate_id):
    """
    Revokes an official certificate (Requirement 10).
    HOD or Admin only.
    """
    cert = get_object_or_404(OfficialAccreditationCertificate.objects.select_related('student', 'department'), certificate_id=certificate_id)

    user = request.user
    is_hod = (is_hod_equivalent(user) and user.department == cert.department)
    is_admin = (user.role == UserRole.ADMIN or user.is_superuser)
    if not (is_hod or is_admin):
        raise PermissionDenied("Only HOD or Administrator can revoke an official certificate.")

    form = RevokeCertificateForm(request.POST)
    if form.is_valid():
        reason = form.cleaned_data['revocation_reason']
        ip_address = get_client_ip(request)
        revoke_official_certificate(
            certificate=cert,
            revoked_by_user=request.user,
            reason=reason,
            ip_address=ip_address,
            user_agent=request.META.get('HTTP_USER_AGENT', '')
        )
        messages.warning(request, f"Official Certificate {cert.certificate_id} has been REVOKED.")
    else:
        messages.error(request, "Revocation requires an official audit justification.")

    return redirect('integrity:certificate_detail', certificate_id=cert.certificate_id)


def public_verify_certificate_view(request, verification_code):
    """
    Public Anti-Tamper QR Verification Endpoint (Requirement 8).
    Accessible without authentication for scanner compatibility.
    Exposes strictly minimal masked information; zero sensitive health diagnosis shown.
    Rate-limited and enumeration-resistant.
    """
    data = verify_certificate_by_code(verification_code)
    ip_address = get_client_ip(request)

    if data.get('is_found'):
        log_integrity_audit(
            action="PUBLIC_QR_VERIFICATION_CHECK",
            target_model="OfficialAccreditationCertificate",
            target_id=data.get('certificate_id', ''),
            actor=request.user if request.user.is_authenticated else None,
            reason="Online QR scan verified certificate authenticity.",
            ip_address=ip_address,
            user_agent=request.META.get('HTTP_USER_AGENT', ''),
            details={'status': data.get('status')}
        )

    return render(request, 'integrity/public_verification.html', {
        'data': data,
        'verification_code': verification_code,
    })


def hash_verification_tool_view(request):
    """
    Cryptographic PDF Hash Verification Tool (Requirement 9).
    Allows uploading a certificate PDF to verify whether its SHA-256 matches the stored record.
    """
    result = None
    if request.method == 'POST':
        form = DocumentHashCheckForm(request.POST, request.FILES)
        if form.is_valid():
            uploaded_file = form.cleaned_data.get('file')
            manual_hash = form.cleaned_data.get('manual_hash')
            exp_id = form.cleaned_data.get('expected_certificate_id')

            if uploaded_file:
                result = verify_pdf_file_integrity(uploaded_file, expected_certificate_id=exp_id)
            elif manual_hash:
                manual_hash = manual_hash.strip().lower()
                matched_cert = OfficialAccreditationCertificate.objects.filter(sha256_hash=manual_hash).first()
                if matched_cert:
                    result = {
                        'match': True,
                        'status': 'VERIFIED_GENUINE_MATCH',
                        'certificate': matched_cert,
                        'computed_hash': manual_hash,
                        'message': f"Hash matches official certificate {matched_cert.certificate_id} (v{matched_cert.version})."
                    }
                else:
                    result = {
                        'match': False,
                        'status': 'UNREGISTERED_OR_TAMPERED',
                        'computed_hash': manual_hash,
                        'message': "No official certificate matches this SHA-256 hash. The record is altered or unrecognized."
                    }
    else:
        form = DocumentHashCheckForm()

    return render(request, 'integrity/hash_checker.html', {
        'form': form,
        'result': result,
    })
