import io
from django.db import transaction
from django.utils import timezone
from typing import Dict, Any

from integrity.models import (
    DocumentAnomalyReport,
    RiskVerificationStatus,
    HumanReviewOutcome,
    AnomalySeverity,
)
from .analyzer import extract_pdf_metadata, detect_metadata_anomalies
from .consistency import evaluate_content_consistency
from .duplicate_detector import compute_stream_hash, check_document_duplicates
from .audit_service import log_integrity_audit
from benefits.models import BenefitTicket


def generate_anomaly_report_id() -> str:
    """Generates server-side unique report ID: ANM-YYYY-NNNNN."""
    year = timezone.now().year
    prefix = f"ANM-{year}-"
    last_rep = DocumentAnomalyReport.objects.filter(report_id__startswith=prefix).order_by('-report_id').first()
    if last_rep:
        try:
            seq = int(last_rep.report_id.split('-')[-1]) + 1
        except (ValueError, IndexError):
            seq = DocumentAnomalyReport.objects.filter(report_id__startswith=prefix).count() + 1
    else:
        seq = 1

    candidate = f"{prefix}{seq:05d}"
    while DocumentAnomalyReport.objects.filter(report_id=candidate).exists():
        seq += 1
        candidate = f"{prefix}{seq:05d}"
    return candidate


@transaction.atomic
def analyze_document_integrity(
    ticket: BenefitTicket,
    file_obj,
    document_name: str = "Attached Evidence",
    document_source: str = "Ticket Evidence",
    extracted_text: str = "",
    extracted_fields: Dict[str, Any] = None,
    user=None,
    ip_address=None,
    user_agent: str = ""
) -> DocumentAnomalyReport:
    """
    Executes a complete multi-layered verification analysis on an evidence document:
    1. PDF metadata analysis
    2. Software alteration and font diversity signals
    3. Cross-record consistency evaluation (USN, Name, Dates, Sessions)
    4. Exact duplicate and high similarity checks
    5. Aggregated risk scoring and audit logging
    """
    file_hash = compute_stream_hash(file_obj)
    file_size = getattr(file_obj, 'size', 0)
    if hasattr(file_obj, 'seek'):
        file_obj.seek(0)

    # 1. Extract PDF Metadata
    pdf_meta = extract_pdf_metadata(file_obj)

    # 2. Collect Signals
    all_signals = []

    # Metadata anomalies
    meta_signals = detect_metadata_anomalies(pdf_meta)
    all_signals.extend(meta_signals)

    # Content consistency
    consistency_signals = evaluate_content_consistency(
        ticket=ticket,
        extracted_text=extracted_text,
        extracted_fields=extracted_fields
    )
    all_signals.extend(consistency_signals)

    # Duplicate & Similarity checks
    duplicate_signals = check_document_duplicates(
        current_ticket=ticket,
        file_hash=file_hash,
        extracted_text=extracted_text
    )
    all_signals.extend(duplicate_signals)

    # Count severities
    crit = sum(1 for s in all_signals if s.get('severity') == AnomalySeverity.CRITICAL)
    high = sum(1 for s in all_signals if s.get('severity') == AnomalySeverity.HIGH)
    med = sum(1 for s in all_signals if s.get('severity') == AnomalySeverity.MEDIUM)
    low = sum(1 for s in all_signals if s.get('severity') == AnomalySeverity.LOW)

    # Determine Risk Verification Status (Requirement 5)
    if crit > 0 or high >= 2:
        status = RiskVerificationStatus.HIGH_PRIORITY_REVIEW
    elif high > 0 or med > 0:
        status = RiskVerificationStatus.NEEDS_REVIEW
    else:
        status = RiskVerificationStatus.NO_ISSUES_DETECTED

    report_id = generate_anomaly_report_id()

    report = DocumentAnomalyReport.objects.create(
        report_id=report_id,
        ticket=ticket,
        document_name=document_name,
        document_source=document_source,
        file_hash=file_hash,
        file_size=file_size,
        pdf_metadata=pdf_meta,
        detected_signals=all_signals,
        status=status,
        critical_count=crit,
        high_count=high,
        medium_count=med,
        low_count=low,
        human_outcome=HumanReviewOutcome.PENDING
    )

    log_integrity_audit(
        action="ANOMALY_SCAN_COMPLETED",
        target_model="DocumentAnomalyReport",
        target_id=report.report_id,
        actor=user,
        reason=f"Multi-layered integrity scan completed. Status: {report.get_status_display()}.",
        ip_address=ip_address,
        user_agent=user_agent,
        details={
            'ticket_number': ticket.ticket_number,
            'file_hash': file_hash,
            'critical': crit,
            'high': high,
            'medium': med,
            'low': low,
            'signals_count': len(all_signals)
        }
    )

    return report


@transaction.atomic
def record_human_anomaly_review(
    report: DocumentAnomalyReport,
    reviewer_user,
    outcome: str,
    notes: str,
    escalate_to_hod: bool = False,
    ip_address=None,
    user_agent=""
) -> DocumentAnomalyReport:
    """
    Records an authorized human reviewer's evaluation on an anomaly report (Requirement 6).
    AI never automatically rejects or verifies claims!
    """
    report.human_outcome = outcome
    report.reviewed_by = reviewer_user
    report.reviewed_at = timezone.now()
    report.review_notes = notes
    report.escalated_to_hod = escalate_to_hod

    if outcome == HumanReviewOutcome.CLEARED:
        report.status = RiskVerificationStatus.VERIFIED_BY_HUMAN
    elif outcome == HumanReviewOutcome.REJECTED:
        report.status = RiskVerificationStatus.VERIFICATION_FAILED
    elif outcome in [HumanReviewOutcome.FLAGGED, HumanReviewOutcome.ESCALATED_HOD]:
        report.status = RiskVerificationStatus.NEEDS_REVIEW

    report.save()

    log_integrity_audit(
        action=f"HUMAN_REVIEW_{outcome}",
        target_model="DocumentAnomalyReport",
        target_id=report.report_id,
        actor=reviewer_user,
        reason=notes,
        ip_address=ip_address,
        user_agent=user_agent,
        details={
            'outcome': outcome,
            'escalated_to_hod': escalate_to_hod,
            'status': report.status
        }
    )

    return report
