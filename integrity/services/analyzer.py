import re
import datetime
import hashlib
from typing import Dict, Any, List, Tuple
import pymupdf as fitz

from integrity.models import AnomalySeverity, RiskVerificationStatus

SUSPECT_EDITING_SOFTWARE = [
    'photoshop', 'canva', 'illustrator', 'gimp', 'coreldraw',
    'inkscape', 'paint.net', 'ilovepdf', 'sejda', 'pdfescape',
    'acrobat touchup', 'foxit phantom', 'wondershare'
]


def extract_pdf_metadata(file_path_or_bytes) -> Dict[str, Any]:
    """
    Extracts comprehensive metadata, font families, and image metrics
    from a PDF document using PyMuPDF (Requirement 1).
    Does not assume metadata proves fraud.
    """
    metadata: Dict[str, Any] = {
        'creator': '',
        'producer': '',
        'creation_date': '',
        'modification_date': '',
        'title': '',
        'author': '',
        'subject': '',
        'page_count': 0,
        'is_encrypted': False,
        'fonts': [],
        'font_count': 0,
        'image_count': 0,
        'total_characters': 0,
        'is_scanned_only': False,
    }

    try:
        if isinstance(file_path_or_bytes, str):
            doc = fitz.open(file_path_or_bytes)
        elif isinstance(file_path_or_bytes, bytes):
            doc = fitz.open(stream=file_path_or_bytes, filetype="pdf")
        elif hasattr(file_path_or_bytes, 'read'):
            b = file_path_or_bytes.read()
            if hasattr(file_path_or_bytes, 'seek'):
                file_path_or_bytes.seek(0)
            doc = fitz.open(stream=b, filetype="pdf")
        else:
            doc = fitz.open(file_path_or_bytes)

        meta = doc.metadata or {}
        metadata['creator'] = str(meta.get('creator') or '').strip()
        metadata['producer'] = str(meta.get('producer') or '').strip()
        metadata['creation_date'] = str(meta.get('creationDate') or '').strip()
        metadata['modification_date'] = str(meta.get('modDate') or '').strip()
        metadata['title'] = str(meta.get('title') or '').strip()
        metadata['author'] = str(meta.get('author') or '').strip()
        metadata['subject'] = str(meta.get('subject') or '').strip()
        metadata['page_count'] = len(doc)
        metadata['is_encrypted'] = doc.is_encrypted

        distinct_fonts = set()
        total_images = 0
        total_chars = 0

        for page in doc:
            # Fonts
            try:
                for font_info in page.get_fonts():
                    # font_info format: (xref, ext, type, basefont, name, encoding)
                    if len(font_info) > 3 and font_info[3]:
                        distinct_fonts.add(str(font_info[3]))
            except Exception:
                pass

            # Images
            try:
                total_images += len(page.get_images())
            except Exception:
                pass

            # Text
            try:
                t = page.get_text()
                total_chars += len(t.strip())
            except Exception:
                pass

        doc.close()

        metadata['fonts'] = sorted(list(distinct_fonts))
        metadata['font_count'] = len(distinct_fonts)
        metadata['image_count'] = total_images
        metadata['total_characters'] = total_chars
        metadata['is_scanned_only'] = (total_chars < 30 and total_images > 0)

    except Exception as e:
        metadata['error'] = str(e)

    return metadata


def parse_pdf_date(date_str: str) -> datetime.datetime:
    """Parses standard PDF dates formatted like 'D:20261129183000Z'."""
    if not date_str:
        return None
    cleaned = re.sub(r"[^0-9]", "", date_str)
    if len(cleaned) >= 8:
        try:
            year = int(cleaned[0:4])
            month = int(cleaned[4:6])
            day = int(cleaned[6:8])
            hour = int(cleaned[8:10]) if len(cleaned) >= 10 else 0
            minute = int(cleaned[10:12]) if len(cleaned) >= 12 else 0
            second = int(cleaned[12:14]) if len(cleaned) >= 14 else 0
            return datetime.datetime(year, month, day, hour, minute, second)
        except Exception:
            return None
    return None


def detect_metadata_anomalies(metadata: Dict[str, Any]) -> List[Dict[str, Any]]:
    """
    Detects potential fraud signals and structural oddities in PDF metadata.
    Guideline: Indicators are flagged for human review, never treated as proof.
    """
    signals = []
    creator_lower = metadata.get('creator', '').lower()
    producer_lower = metadata.get('producer', '').lower()

    # 1. Graphic design editing software signature
    for sw in SUSPECT_EDITING_SOFTWARE:
        if sw in creator_lower or sw in producer_lower:
            matched_app = metadata.get('producer') or metadata.get('creator') or sw
            signals.append({
                'type': 'SOFTWARE_EDIT_DETECTED',
                'severity': AnomalySeverity.HIGH,
                'title': f'Graphic Editing Tool Detected ({matched_app})',
                'description': f'Document producer/creator indicates modification in graphic design software ({matched_app}).',
                'detail': f'Creator: "{metadata.get("creator")}" | Producer: "{metadata.get("producer")}"'
            })
            break

    # 2. Inconsistent creation vs modification date
    c_date = parse_pdf_date(metadata.get('creation_date', ''))
    m_date = parse_pdf_date(metadata.get('modification_date', ''))
    if c_date and m_date:
        if m_date < c_date - datetime.timedelta(minutes=5):
            signals.append({
                'type': 'METADATA_DATE_INCONSISTENCY',
                'severity': AnomalySeverity.MEDIUM,
                'title': 'Modification Date Precedes Creation Date',
                'description': 'PDF timestamps are inverted; modification date is recorded earlier than creation date.',
                'detail': f'Creation: {c_date.strftime("%Y-%m-%d %H:%M")} | Modification: {m_date.strftime("%Y-%m-%d %H:%M")}'
            })

    # 3. Suspicious Font Variety in Single Official Form
    font_count = metadata.get('font_count', 0)
    page_count = metadata.get('page_count', 1)
    if page_count == 1 and font_count >= 8:
        signals.append({
            'type': 'SUSPICIOUS_FONT_VARIETY',
            'severity': AnomalySeverity.MEDIUM,
            'title': f'Unusually High Font Diversity ({font_count} font families)',
            'description': 'A single-page official certificate exhibits an unusually high number of distinct embedded font families, which can occur when text fields are selectively edited.',
            'detail': f'Embedded Fonts: {", ".join(metadata.get("fonts", [])[:6])}...'
        })

    # 4. Hidden or Multi-Layer Overlay Signatures
    if metadata.get('image_count', 0) >= 1 and metadata.get('total_characters', 0) > 800 and font_count >= 4:
        # Document contains both full background scans and overlaid digital font layers
        signals.append({
            'type': 'COMPOSITE_LAYER_DETECTED',
            'severity': AnomalySeverity.LOW,
            'title': 'Composite Image & Digital Text Layers',
            'description': 'Document contains both scanned raster bitmaps and active selectable digital font streams.',
            'detail': f'Images: {metadata.get("image_count")} | Digital characters: {metadata.get("total_characters")}'
        })

    return signals
