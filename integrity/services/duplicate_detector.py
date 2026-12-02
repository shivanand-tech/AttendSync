import hashlib
from typing import Dict, Any, List
from django.db.models import Q

from integrity.models import AnomalySeverity
from benefits.models import BenefitTicket, TicketDocument
from medical.models import MedicalDocument


def compute_stream_hash(file_obj) -> str:
    """Computes SHA-256 hash from file object or bytes."""
    hasher = hashlib.sha256()
    if isinstance(file_obj, (bytes, bytearray)):
        hasher.update(file_obj)
        return hasher.hexdigest()

    if hasattr(file_obj, 'seek'):
        file_obj.seek(0)
    if hasattr(file_obj, 'chunks'):
        for chunk in file_obj.chunks():
            hasher.update(chunk)
    elif hasattr(file_obj, 'read'):
        for chunk in iter(lambda: file_obj.read(65536), b""):
            hasher.update(chunk)
    if hasattr(file_obj, 'seek'):
        file_obj.seek(0)
    return hasher.hexdigest()


def compute_jaccard_similarity(text1: str, text2: str) -> float:
    """Computes token Jaccard similarity between two texts."""
    if not text1 or not text2:
        return 0.0
    tokens1 = set(text1.lower().split())
    tokens2 = set(text2.lower().split())
    if not tokens1 or not tokens2:
        return 0.0
    intersection = tokens1 & tokens2
    union = tokens1 | tokens2
    return len(intersection) / len(union)


def check_document_duplicates(
    current_ticket: BenefitTicket,
    file_hash: str,
    extracted_text: str = ""
) -> List[Dict[str, Any]]:
    """
    Detects duplicate file submissions across the institution using SHA-256 and text similarity (Requirement 4).
    Distinguishes legitimate student reuse from suspicious cross-student file recycling.
    Never automatically rejects duplicates.
    """
    signals = []
    if not file_hash:
        return signals

    current_student = current_ticket.student

    # 1. Exact SHA-256 Hash Matching across existing Anomaly Reports
    from integrity.models import DocumentAnomalyReport

    cross_student_reports = DocumentAnomalyReport.objects.filter(
        file_hash=file_hash
    ).exclude(
        ticket__student=current_student
    ).select_related('ticket', 'ticket__student')

    if cross_student_reports.exists():
        other_matches = []
        for r in cross_student_reports[:3]:
            other_matches.append(f"{r.ticket.student.usn} ({r.ticket.ticket_number})")
        signals.append({
            'type': 'EXACT_DUPLICATE_CROSS_STUDENT',
            'severity': AnomalySeverity.CRITICAL,
            'title': 'Identical Document Submitted by Different Student(s)',
            'description': f'Exact SHA-256 file fingerprint match found in submission(s) by other student(s): {", ".join(other_matches)}.',
            'detail': f'File SHA-256: {file_hash[:16]}... | Found across {cross_student_reports.count()} external record(s).'
        })

    # Exact Hash Matching across MedicalDocuments
    cross_student_med_docs = MedicalDocument.objects.filter(
        file_hash=file_hash
    ).exclude(
        student=current_student
    ).select_related('student', 'ticket')

    if cross_student_med_docs.exists():
        other_matches = [f"{m.student.usn} ({m.document_id})" for m in cross_student_med_docs[:3]]
        signals.append({
            'type': 'EXACT_DUPLICATE_CROSS_STUDENT_MEDICAL',
            'severity': AnomalySeverity.CRITICAL,
            'title': 'Identical Medical Evidence Submitted by Different Student(s)',
            'description': f'Identical clinical document hash submitted under another student account: {", ".join(other_matches)}.',
            'detail': f'File SHA-256: {file_hash[:16]}... | Matches: {", ".join(other_matches)}'
        })

    # 2. Same-student document reuse
    same_student_reuse = DocumentAnomalyReport.objects.filter(
        file_hash=file_hash,
        ticket__student=current_student
    ).exclude(ticket=current_ticket)

    if same_student_reuse.exists():
        prior_tickets = [r.ticket.ticket_number for r in same_student_reuse[:2]]
        signals.append({
            'type': 'DOCUMENT_REUSED_SAME_STUDENT',
            'severity': AnomalySeverity.LOW,
            'title': 'Document Reused from Prior Claim (Same Student)',
            'description': f'This document was previously submitted by the same student on ticket(s): {", ".join(prior_tickets)}. Legitimate in continuous or related claims.',
            'detail': f'Prior claims: {", ".join(prior_tickets)}'
        })

    # 3. High Text Similarity Across Different Students (> 85%)
    if extracted_text and len(extracted_text) > 100:
        recent_other_meds = MedicalDocument.objects.exclude(
            student=current_student
        ).exclude(raw_extracted_text="").order_by('-created_at')[:20]

        for other_doc in recent_other_meds:
            sim = compute_jaccard_similarity(extracted_text, other_doc.raw_extracted_text)
            if sim > 0.88 and other_doc.student.usn != current_student.usn:
                signals.append({
                    'type': 'HIGH_TEXT_SIMILARITY_CROSS_STUDENT',
                    'severity': AnomalySeverity.HIGH,
                    'title': f'High Text Similarity ({int(sim*100)}%) with Unrelated Document',
                    'description': f'Extracted text shows {int(sim*100)}% token similarity with document {other_doc.document_id} submitted by {other_doc.student.usn}.',
                    'detail': f'Comparison target: {other_doc.document_id} ({other_doc.student.usn}) | Similarity: {sim:.2f}'
                })
                break

    return signals
