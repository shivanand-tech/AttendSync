import abc
import datetime
from dataclasses import dataclass, field
from typing import Optional, Dict, Any


@dataclass
class OCRResult:
    """
    Structured outcome of OCR processing.
    Adheres to strict accuracy: never guesses unreadable words;
    uses [Unclear] with field confidence scores.
    """
    raw_text: str = ""
    overall_confidence: float = 0.0
    is_success: bool = True
    error_message: str = ""
    provider_name: str = "AttendSync OCR Engine"

    # Patient & Clinical Attributes
    patient_name: str = ""
    patient_name_confidence: float = 0.0

    document_date: Optional[datetime.date] = None
    doctor_name: str = ""
    doctor_name_confidence: float = 0.0

    hospital_or_clinic: str = ""
    hospital_confidence: float = 0.0

    diagnosis_wording: str = ""
    recommended_rest_start: Optional[datetime.date] = None
    recommended_rest_end: Optional[datetime.date] = None

    admission_date: Optional[datetime.date] = None
    discharge_date: Optional[datetime.date] = None

    medications_wording: str = ""
    signature_stamp_detected: bool = False
    has_unclear_tokens: bool = False

    raw_metadata: Dict[str, Any] = field(default_factory=dict)


class BaseOCRProvider(abc.ABC):
    """
    Abstract interface for provider-independent medical document OCR processing.
    Decoupled from specific vendor SDKs.
    """
    provider_name: str = "BaseOCR"

    @abc.abstractmethod
    def process_document(self, file_path_or_bytes, mime_type: str = "") -> OCRResult:
        """
        Processes a medical scan image (PNG, JPG) or PDF document.
        Returns a structured OCRResult.
        """
        pass
