from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator

from .models import (
    MedicalDocument,
    MedicalDocumentType,
    HumanVerificationStatus,
    validate_medical_file_size
)


class MedicalDocumentUploadForm(forms.ModelForm):
    """
    Upload form for student medical documents and certificates.
    Enforces strict 10MB limit and safe document extensions (.pdf, .png, .jpg, .jpeg).
    """
    file = forms.FileField(
        label="Medical Document / Prescription / Report",
        help_text="Upload scanned document, photo or PDF (max 10MB). Supported: PDF, PNG, JPG, JPEG.",
        validators=[
            FileExtensionValidator(allowed_extensions=['pdf', 'png', 'jpg', 'jpeg']),
            validate_medical_file_size
        ],
        widget=forms.FileInput(attrs={
            'class': 'block w-full text-sm text-gray-700 dark:text-gray-300 border border-gray-300 dark:border-gray-700 rounded-lg cursor-pointer bg-gray-50 dark:bg-gray-800 focus:outline-none focus:border-primary-500',
            'accept': '.pdf,.png,.jpg,.jpeg'
        })
    )
    notes = forms.CharField(
        label="Additional Student Notes (Optional)",
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500',
            'rows': 3,
            'placeholder': 'Provide any relevant context about the clinic visit, doctor consultation, or hospitalization...'
        })
    )

    class Meta:
        model = MedicalDocument
        fields = ['document_type']
        widgets = {
            'document_type': forms.Select(attrs={
                'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
            })
        }


class MedicalTranscriptionCorrectionForm(forms.Form):
    """
    Form used in the side-by-side review interface for reviewers to correct
    and refine OCR-transcribed clinical and administrative fields.
    """
    patient_name = forms.CharField(
        label="Patient / Student Name",
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    document_date = forms.DateField(
        label="Document / Consultation Date",
        required=False,
        widget=forms.DateInput(attrs={
            'type': 'date',
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    doctor_name = forms.CharField(
        label="Consulting Doctor / Physician",
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    hospital_or_clinic = forms.CharField(
        label="Hospital / Clinic / Center",
        max_length=200,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    diagnosis_wording = forms.CharField(
        label="Transcribed Diagnosis / Clinical Notes",
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500',
            'rows': 3,
            'placeholder': 'Verbatim diagnosis phrases as transcribed. Illegible words kept as [Unclear]...'
        })
    )
    recommended_rest_start = forms.DateField(
        label="Recommended Rest Start",
        required=False,
        widget=forms.DateInput(attrs={
            'type': 'date',
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    recommended_rest_end = forms.DateField(
        label="Recommended Rest End",
        required=False,
        widget=forms.DateInput(attrs={
            'type': 'date',
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    admission_date = forms.DateField(
        label="Admission Date (if hospitalized)",
        required=False,
        widget=forms.DateInput(attrs={
            'type': 'date',
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    discharge_date = forms.DateField(
        label="Discharge Date (if hospitalized)",
        required=False,
        widget=forms.DateInput(attrs={
            'type': 'date',
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    medications_wording = forms.CharField(
        label="Medications / Regimen",
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500',
            'rows': 2
        })
    )
    final_transcription_text = forms.CharField(
        label="Full Verbatim Human-Reviewed Transcription",
        required=False,
        widget=forms.Textarea(attrs={
            'class': 'w-full px-3 py-2 font-mono text-xs rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500',
            'rows': 6
        })
    )


class MedicalVerificationForm(forms.Form):
    """
    Form for authorized human reviewer (Lecturer / HOD) to submit verification decision.
    AI never automatically verifies or rejects!
    """
    verification_status = forms.ChoiceField(
        label="Verification Decision",
        choices=[
            (HumanVerificationStatus.VERIFIED, '✓ Verify & Confirm Medical Evidence'),
            (HumanVerificationStatus.CLARIFICATION_REQUESTED, '❓ Request Clarification / Better Scan'),
            (HumanVerificationStatus.REJECTED, '✗ Reject Medical Evidence')
        ],
        widget=forms.Select(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    verification_notes = forms.CharField(
        label="Reviewer Verification Remarks",
        required=True,
        help_text="Mandatory official notes explaining the verification decision for institutional audit.",
        widget=forms.Textarea(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500',
            'rows': 3,
            'placeholder': 'State findings, verification criteria checked, doctor slip validation, or reason for rejection/clarification...'
        })
    )
