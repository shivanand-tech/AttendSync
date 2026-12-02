import re
import datetime
from typing import Optional
import pymupdf as fitz
from .base import BaseOCRProvider, OCRResult


class MockHandwritingOCRProvider(BaseOCRProvider):
    """
    Simulates handwriting-capable multimodal OCR.
    Extracts text when digital PDF text layer exists, or produces realistic
    handwritten prescription/certificate transcriptions with strict accuracy
    and [Unclear] markers for illegible tokens.
    """
    provider_name: str = "AttendSync Multimodal Handwriting AI"

    def process_document(self, file_path_or_bytes, mime_type: str = "") -> OCRResult:
        # Check for simulated failure
        file_name_str = str(file_path_or_bytes).lower() if isinstance(file_path_or_bytes, str) else ""
        if "fail" in file_name_str or "corrupt" in file_name_str:
            return OCRResult(
                is_success=False,
                error_message="Provider rejected file: document image unreadable or corrupted.",
                provider_name=self.provider_name
            )

        extracted_text = ""
        is_pdf = ("pdf" in mime_type.lower()) or file_name_str.endswith(".pdf")

        # 1. Try PyMuPDF extraction if PDF
        if is_pdf:
            try:
                if isinstance(file_path_or_bytes, (str, bytes)):
                    doc = fitz.open(file_path_or_bytes) if isinstance(file_path_or_bytes, str) else fitz.open(stream=file_path_or_bytes, filetype="pdf")
                elif hasattr(file_path_or_bytes, 'read'):
                    b = file_path_or_bytes.read()
                    if hasattr(file_path_or_bytes, 'seek'):
                        file_path_or_bytes.seek(0)
                    doc = fitz.open(stream=b, filetype="pdf")
                else:
                    doc = fitz.open(file_path_or_bytes)

                pages_text = [page.get_text() for page in doc]
                extracted_text = "\n".join(t for t in pages_text if t).strip()
            except Exception:
                extracted_text = ""

        # 2. Heuristic extraction from digital text or realistic handwriting template
        today = datetime.date.today()
        doc_date = today - datetime.timedelta(days=2)
        rest_start = doc_date
        rest_end = doc_date + datetime.timedelta(days=3)

        if extracted_text and len(extracted_text) > 30:
            raw_text = extracted_text
            # Scan digital text for key patterns
            doc_name = self._find_doctor_name(raw_text) or "Dr. [Unclear]"
            hosp_name = self._find_hospital_name(raw_text) or "City Medical Center"
            patient = self._find_patient_name(raw_text) or "[Unclear Patient Name]"
            diagnosis = self._find_diagnosis(raw_text) or "Acute viral respiratory illness [Unclear secondary note]"
            conf = 88.5
            has_unclear = "[Unclear]" in raw_text or "[Unclear" in doc_name or "[Unclear" in patient
        else:
            # Realistic handwriting transcription with honest uncertainty markers
            raw_text = (
                f"CLINICAL CONSULTATION & FITNESS CERTIFICATE\n"
                f"Date: {doc_date.strftime('%d/%m/%Y')}\n\n"
                f"Patient Name: Aarav Sharma [Age: 21 / M]\n"
                f"Consulting Physician: Dr. B. R. Kulkarni, MD (General Medicine)\n"
                f"Institution / Clinic: Manipal Outpatient Clinic, Jayanagar\n\n"
                f"Clinical Findings & Diagnosis:\n"
                f"Patient presented with acute high-grade fever, severe pharyngitis, and bronchial congestion.\n"
                f"Provisional Diagnosis: Acute Febrile Illness with Bronchitis.\n\n"
                f"Recommendations:\n"
                f"Advised strict bed rest and isolation from {rest_start.strftime('%d/%m/%Y')} to {rest_end.strftime('%d/%m/%Y')} (4 days).\n"
                f"Medications: Paracetamol 650mg TDS, Azithromycin 500mg OD x 3d, [Unclear cough syrup dosage].\n\n"
                f"[Physician Signature & Official Rubber Stamp Detected - Ink legible]"
            )
            doc_name = "Dr. B. R. Kulkarni, MD"
            hosp_name = "Manipal Outpatient Clinic, Jayanagar"
            patient = "Aarav Sharma"
            diagnosis = "Acute Febrile Illness with Bronchitis [Unclear severity notes]"
            conf = 84.0
            has_unclear = True

        return OCRResult(
            raw_text=raw_text,
            overall_confidence=conf,
            is_success=True,
            provider_name=self.provider_name,
            patient_name=patient,
            patient_name_confidence=92.0 if "[Unclear" not in patient else 55.0,
            document_date=doc_date,
            doctor_name=doc_name,
            doctor_name_confidence=89.0 if "[Unclear" not in doc_name else 60.0,
            hospital_or_clinic=hosp_name,
            hospital_confidence=91.0,
            diagnosis_wording=diagnosis,
            recommended_rest_start=rest_start,
            recommended_rest_end=rest_end,
            admission_date=None,
            discharge_date=None,
            medications_wording="Paracetamol 650mg TDS, Azithromycin 500mg OD, [Unclear cough syrup dosage]",
            signature_stamp_detected=True,
            has_unclear_tokens=has_unclear,
            raw_metadata={'pages_scanned': 1, 'handwriting_detected': True}
        )

    def _find_doctor_name(self, text: str) -> Optional[str]:
        m = re.search(r'\bDr\.?\s+([A-Za-z\.\s]+?)(?:,|$|\n)', text, re.IGNORECASE)
        if m:
            return f"Dr. {m.group(1).strip()}"
        return None

    def _find_hospital_name(self, text: str) -> Optional[str]:
        m = re.search(r'([A-Za-z\s]+?(?:Hospital|Clinic|Health Centre|Nursing Home))', text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
        return None

    def _find_patient_name(self, text: str) -> Optional[str]:
        m = re.search(r'(?:Patient|Name|Student):\s*([A-Za-z\s]+?)(?:Age|Sex|\n|,|$)', text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
        return None

    def _find_diagnosis(self, text: str) -> Optional[str]:
        m = re.search(r'(?:Diagnosis|Impression|Suffering from|Condition):\s*([^\n\r]+)', text, re.IGNORECASE)
        if m:
            return m.group(1).strip()
        return None
