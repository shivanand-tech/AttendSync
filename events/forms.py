from django import forms
from django.core.exceptions import ValidationError
from .models import (
    Event,
    EventStatus,
    EventType,
    EventApprovalStatus,
    EventParticipant,
    VerificationStatus,
    MatchingStatus
)
from core.models import Department
from benefits.models import BenefitCategory


class EventForm(forms.ModelForm):
    """
    Form for Event Coordinators, HOD, and Admins to create and manage events.
    """
    class Meta:
        model = Event
        fields = [
            'code',
            'name',
            'event_type',
            'category',
            'organizer',
            'institution',
            'start_date',
            'end_date',
            'location',
            'description',
            'eligible_departments',
            'eligible_semesters',
            'session_dates_periods',
            'event_status',
        ]
        widgets = {
            'code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. EVT-2026-SIH01'}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Official Event Name'}),
            'event_type': forms.Select(attrs={'class': 'form-select'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'organizer': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Club, Society, or Company'}),
            'institution': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Host Institution or Organization'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'location': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Campus Hall / Lab / City'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Event details...'}),
            'eligible_departments': forms.CheckboxSelectMultiple(),
            'eligible_semesters': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 3,4,5,6'}),
            'session_dates_periods': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Daily session breakdown, e.g. Day 1: Periods 1-4; Day 2: Full Day'}),
            'event_status': forms.Select(attrs={'class': 'form-select'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        start = cleaned_data.get('start_date')
        end = cleaned_data.get('end_date')
        if start and end and start > end:
            self.add_error('end_date', "End date cannot be earlier than start date.")
        return cleaned_data


class EventImportUploadForm(forms.Form):
    """
    Form to upload PDF, Excel (.xlsx), or CSV participant list for an event.
    """
    file = forms.FileField(
        required=True,
        help_text="Upload official participant roster in PDF (.pdf), Excel (.xlsx), or CSV (.csv) format (Max 10MB).",
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.pdf,.xlsx,.csv'})
    )
    custom_usn_col = forms.IntegerField(
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 0 or 1', 'min': 0}),
        help_text="Optional custom USN column index (0-based) if headers are not recognized."
    )
    custom_name_col = forms.IntegerField(
        required=False,
        widget=forms.NumberInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 1 or 2', 'min': 0}),
        help_text="Optional custom Student Name column index (0-based)."
    )

    def clean_file(self):
        f = self.cleaned_data.get('file')
        if f:
            ext = f.name.split('.')[-1].lower()
            if ext not in ['pdf', 'xlsx', 'csv']:
                raise ValidationError("Only .pdf, .xlsx, and .csv files are permitted.")
            if f.size > 10 * 1024 * 1024:
                raise ValidationError("File size exceeds 10MB limit.")
        return f


class BatchCertificationForm(forms.Form):
    """
    Coordinator confirmation and certification form.
    """
    certification_notes = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'e.g. Attendance verified through gate register, signed physical roster, and event coordinator check.'}),
        required=True,
        help_text="Official coordinator certification notes."
    )
    confirm_certification = forms.BooleanField(
        required=True,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        label="I certify that I have verified the authenticity of the participant list and sessions attended under institutional honor code."
    )
