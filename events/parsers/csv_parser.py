import csv
import io
from typing import List, Dict, Any, Tuple
from .excel_parser import sanitize_cell_value, detect_excel_headers


def parse_csv_participants(file_path_or_bytes, custom_mapping: Dict[str, Any] = None) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """
    Parses participant list from CSV file with formula sanitization and column detection.
    """
    diagnostics = {
        'total_rows_scanned': 0,
        'detected_mapping': {},
        'unmapped_warning': False,
        'message': ''
    }

    try:
        if isinstance(file_path_or_bytes, str):
            with open(file_path_or_bytes, 'r', encoding='utf-8-sig', errors='replace') as f:
                content = f.read()
        elif isinstance(file_path_or_bytes, bytes):
            content = file_path_or_bytes.decode('utf-8-sig', errors='replace')
        elif hasattr(file_path_or_bytes, 'read'):
            raw = file_path_or_bytes.read()
            if hasattr(file_path_or_bytes, 'seek'):
                file_path_or_bytes.seek(0)
            if isinstance(raw, bytes):
                content = raw.decode('utf-8-sig', errors='replace')
            else:
                content = str(raw)
        else:
            diagnostics['message'] = "Invalid input file type."
            return [], diagnostics
    except Exception as e:
        diagnostics['message'] = f"Unable to read CSV file: {str(e)}"
        return [], diagnostics

    reader = csv.reader(io.StringIO(content))
    all_raw_rows = []
    for r in reader:
        cleaned_row = [sanitize_cell_value(c) for c in r]
        if any(cleaned_row):
            all_raw_rows.append(cleaned_row)

    if not all_raw_rows:
        diagnostics['message'] = "CSV file is empty."
        return [], diagnostics

    diagnostics['total_rows_scanned'] = len(all_raw_rows)

    # Detect header row
    header_idx = 0
    mapping = custom_mapping or {}

    if not mapping or mapping.get('usn') is None or mapping.get('usn') == -1:
        for r_idx in range(min(5, len(all_raw_rows))):
            cand_mapping = detect_excel_headers(all_raw_rows[r_idx])
            if cand_mapping['usn'] != -1 or cand_mapping['name'] != -1:
                header_idx = r_idx
                mapping = cand_mapping
                break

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

        rows.append({
            'usn': str(raw_usn).upper().strip(),
            'name': str(raw_name).strip(),
            'role': str(raw_role).strip() or "Participant",
            'dates': str(raw_dates).strip(),
            'sessions': str(raw_sessions).strip(),
            'source_row': f"Row {row_num}",
            'raw_text': ' | '.join(r)
        })

    diagnostics['message'] = f"Successfully parsed {len(rows)} data row(s) from CSV."
    return rows, diagnostics
