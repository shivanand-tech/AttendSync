import re
import datetime
from typing import Dict, Any, List
from django.utils import timezone

from integrity.models import AnomalySeverity
from benefits.models import BenefitTicket
from academic.models import StudentProfile


def normalize_str(s: str) -> str:
    """Removes non-alphanumeric chars and normalizes whitespace."""
    if not s:
        return ""
    return re.sub(r"[^a-zA-Z0-9\s]", "", s).strip().lower()


def evaluate_content_consistency(
    ticket: BenefitTicket,
    extracted_text: str = "",
    extracted_fields: Dict[str, Any] = None
) -> List[Dict[str, Any]]:
    """
    Evaluates consistency between ticket application claims and document contents (Requirement 3).
    Flags contradictions for human review without accusing students.
    """
    signals = []
    extracted_fields = extracted_fields or {}
    text_lower = (extracted_text or "").lower()
    student = ticket.student
    student_user = student.user

    # 1. USN Consistency Check
    expected_usn = student.usn.upper()
    usn_patterns = [
        re.compile(r"\b[1-4][A-Z]{2}\d{2}[A-Z]{2}\d{3}\b", re.IGNORECASE),
        re.compile(r"\b(?:[0-9]{2}[A-Z]{2,4}[0-9]{3,4}|[A-Z]{2,4}[0-9]{2}[A-Z]{2,3}[0-9]{3,4})\b", re.IGNORECASE)
    ]
    found_usns = set()
    for pat in usn_patterns:
        for match in pat.finditer(extracted_text or ""):
            candidate = match.group(0).upper()
            found_usns.add(candidate)

    if found_usns:
        if expected_usn not in found_usns:
            other_usns = ", ".join(list(found_usns)[:3])
            signals.append({
                'type': 'USN_CONTRADICTION',
                'severity': AnomalySeverity.CRITICAL,
                'title': f'USN Contradiction Detected (Expected: {expected_usn})',
                'description': f'Document text contains USN identifier(s) ({other_usns}) that do not match the applying student ({expected_usn}).',
                'detail': f'Student USN: {expected_usn} | Document extracted USNs: {other_usns}'
            })

    # 2. Student Name Consistency Check
    student_name = student_user.full_name or student_user.username
    doc_patient_name = extracted_fields.get('patient_name') or ""
    if doc_patient_name and "[unclear" not in doc_patient_name.lower():
        norm_expected = normalize_str(student_name)
        norm_doc = normalize_str(doc_patient_name)
        # Check if first/last tokens overlap
        exp_tokens = set(norm_expected.split())
        doc_tokens = set(norm_doc.split())
        if exp_tokens and doc_tokens and not (exp_tokens & doc_tokens):
            signals.append({
                'type': 'NAME_CONTRADICTION',
                'severity': AnomalySeverity.HIGH,
                'title': f'Name Contradiction Detected ("{doc_patient_name}")',
                'description': f'Extracted name in document ("{doc_patient_name}") differs markedly from the student applicant ("{student_name}").',
                'detail': f'Applicant: {student_name} | Document Name: {doc_patient_name}'
            })

    # 3. Date Consistency & Claim Period Analysis
    ticket_start = ticket.start_date
    ticket_end = ticket.end_date

    # Document / Certificate Date
    doc_date = extracted_fields.get('document_date')
    if isinstance(doc_date, str):
        try:
            doc_date = datetime.date.fromisoformat(doc_date)
        except Exception:
            doc_date = None

    if doc_date:
        # Flag if document date is vastly in the future or more than 60 days before the claim
        if doc_date > ticket_end + datetime.timedelta(days=15):
            signals.append({
                'type': 'DOCUMENT_DATE_FUTURE',
                'severity': AnomalySeverity.MEDIUM,
                'title': 'Document Date Occurs After Claimed Absence',
                'description': f'Document is dated {doc_date.strftime("%d/%m/%Y")}, which is after the claimed absence end date ({ticket_end.strftime("%d/%m/%Y")}).',
                'detail': f'Claim Window: {ticket_start} to {ticket_end} | Doc Date: {doc_date}'
            })
        elif doc_date < ticket_start - datetime.timedelta(days=60):
            signals.append({
                'type': 'DOCUMENT_DATE_STALE',
                'severity': AnomalySeverity.HIGH,
                'title': 'Document Date Substantially Precedes Claim Window',
                'description': f'Document is dated {doc_date.strftime("%d/%m/%Y")}, more than 60 days before the claimed event/absence ({ticket_start.strftime("%d/%m/%Y")}).',
                'detail': f'Claim Window: {ticket_start} to {ticket_end} | Doc Date: {doc_date}'
            })

    # 4. Hospitalization Window Consistency
    adm_date = extracted_fields.get('admission_date')
    dis_date = extracted_fields.get('discharge_date')
    if isinstance(adm_date, str):
        try:
            adm_date = datetime.date.fromisoformat(adm_date)
        except Exception:
            adm_date = None
    if isinstance(dis_date, str):
        try:
            dis_date = datetime.date.fromisoformat(dis_date)
        except Exception:
            dis_date = None

    if adm_date and dis_date and dis_date < adm_date:
        signals.append({
            'type': 'INVERTED_HOSPITAL_DATES',
            'severity': AnomalySeverity.CRITICAL,
            'title': 'Hospital Discharge Date Precedes Admission Date',
            'description': 'Discharge date occurs before admission date in clinical fields.',
            'detail': f'Admission: {adm_date} | Discharge: {dis_date}'
        })

    # 5. Event Participant Roster Consistency
    if ticket.linked_participant:
        participant = ticket.linked_participant
        # If coordinator marked flagged on roster but student applied anyway
        if participant.verification_status == 'FLAGGED':
            signals.append({
                'type': 'ROSTER_STATUS_FLAGGED',
                'severity': AnomalySeverity.HIGH,
                'title': 'Event Participant Roster Flagged by Coordinator',
                'description': f'Official participant list marks student record as FLAGGED: "{participant.comments}".',
                'detail': f'Participant Source: {participant.get_participant_source_display()}'
            })

    return signals
