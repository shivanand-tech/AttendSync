import re
import pymupdf as fitz
from typing import List, Dict, Any, Tuple


USN_PATTERNS = [
    # VTU / Karnataka standard: 1[A-Z]{2}\d{2}[A-Z]{2}\d{3} e.g. 1CS21CS001, 1RV22EC045
    re.compile(r'\b[1-4][A-Z]{2}\d{2}[A-Z]{2}\d{3}\b', re.IGNORECASE),
    # Common college USNs: 2 digits, 2-4 letters, 3-4 digits e.g. 21BCS045, or letters-digits-letters-digits
    re.compile(r'\b(?:[0-9]{2}[A-Z]{2,4}[0-9]{3,4}|[A-Z]{2,4}[0-9]{2}[A-Z]{2,3}[0-9]{3,4})\b', re.IGNORECASE),
]


def extract_usn_from_text(text: str) -> str:
    """Finds first matching USN in text string."""
    if not text:
        return ""
    for pattern in USN_PATTERNS:
        match = pattern.search(text)
        if match:
            return match.group(0).upper().strip()
    return ""


def clean_name(name_candidate: str) -> str:
    """Removes stray symbols, numbers, and cleans whitespace."""
    if not name_candidate:
        return ""
    # Remove leading numbering like "1. ", "01 - "
    cleaned = re.sub(r'^\s*\d+[\.\-\)]\s*', '', name_candidate)
    # Remove trailing commas, pipes
    cleaned = re.sub(r'[|,;]+$', '', cleaned)
    # Remove non-name characters but allow letters, spaces, dots, hyphens
    cleaned = re.sub(r'[^a-zA-Z\s\.\'-]', '', cleaned)
    return ' '.join(cleaned.split()).strip()


def parse_pdf_participants(file_path_or_bytes) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Parses participant rosters from a PDF document using PyMuPDF.
    Returns:
        rows: List of extracted participant dictionaries
        diagnostics: Metadata including total pages, scanned PDF flag, text length
    """
    diagnostics = {
        'total_pages': 0,
        'total_chars': 0,
        'is_scanned_pdf': False,
        'tables_found': 0,
        'message': ''
    }

    try:
        if isinstance(file_path_or_bytes, (str, bytes)):
            if isinstance(file_path_or_bytes, str):
                doc = fitz.open(file_path_or_bytes)
            else:
                doc = fitz.open(stream=file_path_or_bytes, filetype="pdf")
        elif hasattr(file_path_or_bytes, 'read'):
            # Django UploadedFile or file-like
            file_bytes = file_path_or_bytes.read()
            if hasattr(file_path_or_bytes, 'seek'):
                file_path_or_bytes.seek(0)
            doc = fitz.open(stream=file_bytes, filetype="pdf")
        else:
            doc = fitz.open(file_path_or_bytes)
    except Exception as e:
        diagnostics['message'] = f"Unable to open PDF document: {str(e)}"
        return [], diagnostics

    diagnostics['total_pages'] = len(doc)
    all_text = ""
    rows = []
    seen_usns = set()

    for page_idx in range(len(doc)):
        page = doc[page_idx]
        page_text = page.get_text() or ""
        all_text += page_text

        # 1. Try PyMuPDF structured table extraction first if available
        tables = []
        try:
            tab_finder = page.find_tables()
            if tab_finder and tab_finder.tables:
                tables = tab_finder.tables
                diagnostics['tables_found'] += len(tables)
        except Exception:
            tables = []

        if tables:
            for tab in tables:
                tab_data = tab.extract()
                if not tab_data or len(tab_data) < 2:
                    continue
                
                # Check header row to identify column positions
                header = [str(c or '').strip().lower() for c in tab_data[0]]
                usn_col = -1
                name_col = -1
                role_col = -1
                dates_col = -1

                for idx, h in enumerate(header):
                    if any(term in h for term in ['usn', 'roll', 'reg', 'id']):
                        usn_col = idx
                    elif any(term in h for term in ['name', 'student', 'candidate', 'participant']):
                        name_col = idx
                    elif any(term in h for term in ['role', 'prize', 'award', 'rank', 'status']):
                        role_col = idx
                    elif any(term in h for term in ['date', 'session', 'day']):
                        dates_col = idx

                # Process table rows
                for row_idx, r in enumerate(tab_data[1:], start=1):
                    if not any(r):
                        continue
                    row_str = ' '.join(str(cell or '') for cell in r)
                    
                    found_usn = ""
                    if usn_col != -1 and usn_col < len(r) and r[usn_col]:
                        found_usn = extract_usn_from_text(str(r[usn_col]))
                    if not found_usn:
                        found_usn = extract_usn_from_text(row_str)

                    if not found_usn:
                        continue

                    # Extract name
                    found_name = ""
                    if name_col != -1 and name_col < len(r) and r[name_col]:
                        found_name = clean_name(str(r[name_col]))
                    if not found_name:
                        # Extract from other cells
                        for c_idx, cell in enumerate(r):
                            if c_idx != usn_col and cell:
                                c_clean = clean_name(str(cell))
                                if len(c_clean) > 2 and not extract_usn_from_text(c_clean):
                                    found_name = c_clean
                                    break

                    role_str = str(r[role_col]).strip() if (role_col != -1 and role_col < len(r) and r[role_col]) else "Participant"
                    dates_str = str(r[dates_col]).strip() if (dates_col != -1 and dates_col < len(r) and r[dates_col]) else ""

                    rows.append({
                        'usn': found_usn,
                        'name': found_name or "Unknown Participant",
                        'role': role_str,
                        'dates': dates_str,
                        'sessions': "",
                        'source_row': f"Page {page_idx+1}, Table Row {row_idx}",
                        'raw_text': row_str.strip()
                    })
                    seen_usns.add(found_usn)

        # 2. If no table parsed or few rows found, parse line by line
        if not rows:
            lines = [l.strip() for l in page_text.split('\n') if l.strip()]
            for line_idx, line in enumerate(lines):
                found_usn = extract_usn_from_text(line)
                if found_usn:
                    # Remove USN from line to look for student name
                    remaining = line.replace(found_usn, '').strip()
                    cand_name = clean_name(remaining)

                    # If remaining line has no name, look at previous or next line
                    if not cand_name:
                        if line_idx > 0 and len(clean_name(lines[line_idx-1])) > 2 and not extract_usn_from_text(lines[line_idx-1]):
                            cand_name = clean_name(lines[line_idx-1])
                        elif line_idx + 1 < len(lines) and len(clean_name(lines[line_idx+1])) > 2 and not extract_usn_from_text(lines[line_idx+1]):
                            cand_name = clean_name(lines[line_idx+1])

                    rows.append({
                        'usn': found_usn,
                        'name': cand_name or "Participant",
                        'role': "Participant",
                        'dates': "",
                        'sessions': "",
                        'source_row': f"Page {page_idx+1}, Line {line_idx+1}",
                        'raw_text': line
                    })
                    seen_usns.add(found_usn)

    diagnostics['total_chars'] = len(all_text.strip())
    # Detect scanned PDF: total text less than 25 chars across entire document
    if diagnostics['total_chars'] < 25 and diagnostics['total_pages'] > 0:
        diagnostics['is_scanned_pdf'] = True
        diagnostics['message'] = "Insufficient selectable text layer detected. This appears to be a scanned document image and requires optical character recognition (OCR)."
    else:
        diagnostics['message'] = f"Successfully parsed {len(rows)} participant entries from {diagnostics['total_pages']} PDF page(s)."

    return rows, diagnostics
