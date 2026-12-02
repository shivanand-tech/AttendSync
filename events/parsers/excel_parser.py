import io
import re
import openpyxl
from typing import List, Dict, Any, Tuple


USN_PATTERNS = [
    re.compile(r'\b[1-4][A-Z]{2}\d{2}[A-Z]{2}\d{3}\b', re.IGNORECASE),
    re.compile(r'\b(?:[0-9]{2}[A-Z]{2,4}[0-9]{3,4}|[A-Z]{2,4}[0-9]{2}[A-Z]{2,3}[0-9]{3,4})\b', re.IGNORECASE),
]


def sanitize_cell_value(val) -> str:
    """
    Prevents spreadsheet formula injection by stripping leading formula triggers.
    Never executes arbitrary spreadsheet content.
    """
    if val is None:
        return ""
    s = str(val).strip()
    # Strip dangerous formula prefixes
    while s.startswith(('=', '+', '-', '@', '\t', '\r')):
        s = s[1:].strip()
    return s


def detect_excel_headers(header_row: List[str]) -> Dict[str, int]:
    """
    Scans row values to identify column indices for USN, Student Name, Role, Dates, Sessions.
    """
    mapping = {'usn': -1, 'name': -1, 'role': -1, 'dates': -1, 'sessions': -1}
    for idx, cell in enumerate(header_row):
        val = str(cell or '').strip().lower()
        if not val:
            continue
        if mapping['usn'] == -1 and any(k in val for k in ['usn', 'roll', 'reg', 'registration', 'student_id', 'id']):
            mapping['usn'] = idx
        elif mapping['name'] == -1 and any(k in val for k in ['name', 'student_name', 'full_name', 'candidate', 'participant']):
            mapping['name'] = idx
        elif mapping['role'] == -1 and any(k in val for k in ['role', 'position', 'award', 'rank', 'status', 'prize']):
            mapping['role'] = idx
        elif mapping['dates'] == -1 and any(k in val for k in ['date', 'dates', 'day', 'days']):
            mapping['dates'] = idx
        elif mapping['sessions'] == -1 and any(k in val for k in ['session', 'sessions', 'period', 'periods', 'slot']):
            mapping['sessions'] = idx
    return mapping


def parse_excel_participants(file_path_or_bytes, custom_mapping: Dict[str, Any] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Parses participant list from Excel (.xlsx) workbook using OpenPyXL.
    Guarantees no formula execution (data_only=True).
    """
    diagnostics = {
        'sheet_name': '',
        'total_rows_scanned': 0,
        'detected_mapping': {},
        'unmapped_warning': False,
        'message': ''
    }

    try:
        if isinstance(file_path_or_bytes, (str, bytes)):
            if isinstance(file_path_or_bytes, str):
                wb = openpyxl.load_workbook(file_path_or_bytes, data_only=True)
            else:
                wb = openpyxl.load_workbook(io.BytesIO(file_path_or_bytes), data_only=True)
        elif hasattr(file_path_or_bytes, 'read'):
            file_bytes = file_path_or_bytes.read()
            if hasattr(file_path_or_bytes, 'seek'):
                file_path_or_bytes.seek(0)
            wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)
        else:
            wb = openpyxl.load_workbook(file_path_or_bytes, data_only=True)
    except Exception as e:
        diagnostics['message'] = f"Unable to read Excel workbook: {str(e)}"
        return [], diagnostics

    sheet = wb.active
    diagnostics['sheet_name'] = sheet.title
    all_raw_rows = []

    for row in sheet.iter_rows(values_only=True):
        cleaned_row = [sanitize_cell_value(c) for c in row]
        if any(cleaned_row):
            all_raw_rows.append(cleaned_row)

    if not all_raw_rows:
        diagnostics['message'] = "Spreadsheet is empty."
        return [], diagnostics

    diagnostics['total_rows_scanned'] = len(all_raw_rows)

    # Find header row (check first 5 rows)
    header_idx = 0
    mapping = custom_mapping or {}
    
    if not mapping or mapping.get('usn') is None or mapping.get('usn') == -1:
        for r_idx in range(min(5, len(all_raw_rows))):
            cand_mapping = detect_excel_headers(all_raw_rows[r_idx])
            if cand_mapping['usn'] != -1 or cand_mapping['name'] != -1:
                header_idx = r_idx
                mapping = cand_mapping
                break

    # If still unmapped, default usn to col 0, name to col 1
    if mapping.get('usn') is None or mapping.get('usn') == -1:
        mapping['usn'] = 0
        diagnostics['unmapped_warning'] = True
    if mapping.get('name') is None or mapping.get('name') == -1:
        mapping['name'] = 1 if len(all_raw_rows[0]) > 1 else 0

    diagnostics['detected_mapping'] = mapping

    data_rows = all_raw_rows[header_idx + 1:]
    rows = []

    usn_col = int(mapping.get('usn', 0))
    name_col = int(mapping.get('name', 1)) if mapping.get('name') is not None else -1
    role_col = int(mapping.get('role', -1)) if mapping.get('role') is not None else -1
    dates_col = int(mapping.get('dates', -1)) if mapping.get('dates') is not None else -1
    sessions_col = int(mapping.get('sessions', -1)) if mapping.get('sessions') is not None else -1

    for row_num, r in enumerate(data_rows, start=header_idx + 2):
        if not any(r):
            continue

        raw_usn = r[usn_col] if usn_col < len(r) else ""
        raw_name = r[name_col] if (name_col != -1 and name_col < len(r)) else ""
        raw_role = r[role_col] if (role_col != -1 and role_col < len(r)) else "Participant"
        raw_dates = r[dates_col] if (dates_col != -1 and dates_col < len(r)) else ""
        raw_sessions = r[sessions_col] if (sessions_col != -1 and sessions_col < len(r)) else ""

        # Normalize USN
        usn_clean = str(raw_usn).upper().strip()
        name_clean = str(raw_name).strip()

        rows.append({
            'usn': usn_clean,
            'name': name_clean,
            'role': str(raw_role).strip() or "Participant",
            'dates': str(raw_dates).strip(),
            'sessions': str(raw_sessions).strip(),
            'source_row': f"Row {row_num}",
            'raw_text': ' | '.join(r)
        })

    diagnostics['message'] = f"Successfully parsed {len(rows)} data row(s) from sheet '{diagnostics['sheet_name']}'."
    return rows, diagnostics
