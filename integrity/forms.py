from django import forms
from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator

from .models import HumanReviewOutcome, CertificateStatus


class HumanAnomalyReviewForm(forms.Form):
    """
    Form for authorized staff (Lecturer / HOD) to submit evaluation of flagged document anomalies.
    AI never automatically rejects!
    """
    human_outcome = forms.ChoiceField(
        label="Review Decision",
        choices=[
            (HumanReviewOutcome.CLEARED, '✓ Clear & Verify Genuine (Discrepancy Explained)'),
            (HumanReviewOutcome.FLAGGED, '⚠ Flag with Caution (Needs Lecturer Clarification)'),
            (HumanReviewOutcome.ESCALATED_HOD, '⚡ Escalate to HOD (Potential Policy Breach / Tampering)'),
            (HumanReviewOutcome.REJECTED, '✗ Reject Evidence (Confirmed Tampering / Fraud Inconsistency)'),
        ],
        widget=forms.Select(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500'
        })
    )
    escalate_to_hod = forms.BooleanField(
        label="Escalate directly to HOD for formal inquiry",
        required=False,
        widget=forms.CheckboxInput(attrs={
            'class': 'form-check-input me-2'
        })
    )
    review_notes = forms.CharField(
        label="Reviewer Explanation & Audit Rationale",
        required=True,
        help_text="Mandatory institutional justification explaining why anomalies were cleared, flagged, or rejected.",
        widget=forms.Textarea(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500',
            'rows': 4,
            'placeholder': 'Detail the findings, verified original contacts, doctor validation, or reasons for rejection...'
        })
    )


class RevokeCertificateForm(forms.Form):
    """
    Form for HOD/Admin to formally revoke an issued accreditation certificate.
    """
    revocation_reason = forms.CharField(
        label="Revocation Rationale (Audit Logged)",
        required=True,
        help_text="State the formal reason for revoking this issued attendance accreditation.",
        widget=forms.Textarea(attrs={
            'class': 'w-full px-3 py-2 text-sm rounded-lg border border-gray-300 dark:border-gray-700 dark:bg-gray-800 dark:text-white focus:ring-2 focus:ring-primary-500',
            'rows': 3,
            'placeholder': 'e.g. Subsequent discovery of forged supporting documents; retroactive attendance cancellation...'
        })
    )


class DocumentHashCheckForm(forms.Form):
    """
    Form for verifying the cryptographic integrity of an official AttendSync certificate PDF.
    """
    file = forms.FileField(
        label="Upload Certificate PDF to Verify",
        required=False,
        validators=[FileExtensionValidator(allowed_extensions=['pdf'])],
        widget=forms.FileInput(attrs={
            'class': 'block w-full text-sm text-gray-700 border border-gray-300 rounded-lg cursor-pointer bg-gray-50 focus:outline-none',
            'accept': '.pdf'
        })
    )
    manual_hash = forms.CharField(
        label="Or Enter SHA-256 Hash",
        max_length=64,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control font-monospace text-sm',
            'placeholder': 'e.g. 7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069'
        })
    )
    expected_certificate_id = forms.CharField(
        label="Certificate ID (Optional Check)",
        max_length=50,
        required=False,
        widget=forms.TextInput(attrs={
            'class': 'form-control font-monospace text-sm',
            'placeholder': 'e.g. CERT-2026-00001'
        })
    )

    def clean(self):
        cleaned_data = super().clean()
        file_obj = cleaned_data.get('file')
        manual_hash = cleaned_data.get('manual_hash')
        if not file_obj and not manual_hash:
            raise ValidationError("Please provide either a PDF file to scan or a 64-character SHA-256 hash.")
        return cleaned_data
