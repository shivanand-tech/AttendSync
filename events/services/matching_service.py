import re
from typing import Dict, Any, Tuple, Optional
from academic.models import StudentProfile
from events.models import MatchingStatus


USN_VALIDATION_REGEX = re.compile(r'^[1-4]?[A-Z]{2}\d{2}[A-Z]{2}\d{3}$', re.IGNORECASE)


def is_valid_usn_format(usn: str) -> bool:
    """Checks if USN string adheres to standard university seat number format."""
    if not usn or len(usn) < 7 or len(usn) > 15:
        return False
    # VTU format e.g. 1CS21CS001, or general institutional pattern
    if USN_VALIDATION_REGEX.match(usn):
        return True
    # General fallback: must have both letters and digits and no spaces
    has_letters = bool(re.search(r'[A-Za-z]', usn))
    has_digits = bool(re.search(r'\d', usn))
    no_whitespace = not bool(re.search(r'\s', usn))
    return has_letters and has_digits and no_whitespace


def normalize_name(name: str) -> str:
    """Normalizes string for comparison."""
    if not name:
        return ""
    # Lowercase, remove titles like Mr, Ms, Prof
    cleaned = re.sub(r'\b(mr|ms|miss|mrs|dr|prof)\b[\.\s]*', '', name.lower())
    # Remove non-alphabet characters
    cleaned = re.sub(r'[^a-z\s]', '', cleaned)
    tokens = [t for t in cleaned.split() if t]
    tokens.sort()
    return ' '.join(tokens)


def names_are_compatible(name1: str, name2: str) -> bool:
    """
    Checks if two student names are compatible.
    Supports partial initialisms, token subsets, or reordered names.
    e.g. "Aarav Sharma" vs "Sharma Aarav" -> True
    "Aarav S" vs "Aarav Sharma" -> True
    "Aarav Sharma" vs "Bhavana Gowda" -> False
    """
    n1 = normalize_name(name1)
    n2 = normalize_name(name2)
    if not n1 or not n2:
        return True  # If one is blank, do not treat as mismatch

    if n1 == n2:
        return True

    tokens1 = set(n1.split())
    tokens2 = set(n2.split())

    # Token overlap
    overlap = tokens1.intersection(tokens2)
    if len(overlap) >= min(len(tokens1), len(tokens2)):
        return True

    # Initial check (e.g. "S Aarav" vs "Sharma Aarav")
    for t1 in tokens1:
        for t2 in tokens2:
            if t1 == t2:
                return True
            if len(t1) == 1 and t2.startswith(t1):
                return True
            if len(t2) == 1 and t1.startswith(t2):
                return True

    return False


def match_student_row(row_data: Dict[str, Any], seen_usns_in_batch: set) -> Tuple[str, Optional[StudentProfile], Dict[str, Any]]:
    """
    Executes Phase 5 matching rules for a single parsed row:
    1. USN presence
    2. USN format validation
    3. Duplicate detection within the import batch
    4. Exact USN lookup in StudentProfile
    5. Secondary name verification (Exact Match vs Name Mismatch)
    6. Never guesses or matches uncertain students based on name alone!
    """
    raw_usn = (row_data.get('usn') or "").strip().upper()
    source_name = (row_data.get('name') or "").strip()

    diagnostics = {
        'source_usn': raw_usn,
        'source_name': source_name,
        'matched_usn': '',
        'matched_name': '',
        'department': '',
        'semester': '',
        'warning': ''
    }

    # 1. Missing USN
    if not raw_usn:
        return MatchingStatus.MISSING_USN, None, diagnostics

    # 2. Invalid USN format
    if not is_valid_usn_format(raw_usn):
        diagnostics['warning'] = f"USN '{raw_usn}' does not conform to valid university format."
        return MatchingStatus.INVALID_USN, None, diagnostics

    # 3. Duplicate USN within batch
    if raw_usn in seen_usns_in_batch:
        diagnostics['warning'] = f"USN '{raw_usn}' is listed multiple times in the import file."
        return MatchingStatus.DUPLICATE_ENTRY, None, diagnostics

    seen_usns_in_batch.add(raw_usn)

    # 4. Lookup StudentProfile primarily by USN
    student = StudentProfile.objects.filter(usn__iexact=raw_usn).select_related('department').first()

    if not student:
        diagnostics['warning'] = f"Student with USN '{raw_usn}' not found in enrolled institutional database."
        return MatchingStatus.STUDENT_NOT_FOUND, None, diagnostics

    diagnostics['matched_usn'] = student.usn
    diagnostics['matched_name'] = student.full_name
    diagnostics['department'] = student.department.code if student.department else "N/A"
    diagnostics['semester'] = str(student.semester)

    # 5. Secondary Name Verification
    if names_are_compatible(source_name, student.full_name):
        return MatchingStatus.EXACT_MATCH, student, diagnostics
    else:
        diagnostics['warning'] = f"Name mismatch: File lists '{source_name}', but system record has '{student.full_name}'."
        return MatchingStatus.NAME_MISMATCH, student, diagnostics
