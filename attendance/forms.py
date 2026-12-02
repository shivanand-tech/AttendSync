from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from academic.models import ClassSection, LecturerProfile, StudentProfile, Subject, SubjectAssignment
from core.models import Department
from .models import (
    AdjustmentStatus, AttendancePolicy, AttendanceRecord,
    AttendanceCorrectionRequest, CalculationRule, ClassSession,
    PhysicalAttendance, SessionStatus, SessionType
)


class ClassSessionCreateForm(forms.ModelForm):
    """
    Form for lecturers to schedule and initiate attendance marking for a class session.
    Strictly filters subjects and sections to those assigned to the lecturer.
    """
    class Meta:
        model = ClassSession
        fields = ['class_section', 'subject', 'date', 'period_number', 'session_type', 'topics_covered']
        widgets = {
            'class_section': forms.Select(attrs={'class': 'form-select', 'id': 'id_class_section'}),
            'subject': forms.Select(attrs={'class': 'form-select', 'id': 'id_subject'}),
            'date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'period_number': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 10}),
            'session_type': forms.Select(attrs={'class': 'form-select'}),
            'topics_covered': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Key syllabus topics or lab exercise details...'}),
        }

    def __init__(self, *args, lecturer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.lecturer = lecturer
        if not self.initial.get('date'):
            self.fields['date'].initial = timezone.now().date()

        if lecturer:
            # Filter subjects and sections to only those assigned to this lecturer
            assignments = SubjectAssignment.objects.filter(lecturer=lecturer, is_active=True).select_related('subject', 'class_section')
            allowed_section_ids = assignments.values_list('class_section_id', flat=True).distinct()
            allowed_subject_ids = assignments.values_list('subject_id', flat=True).distinct()

            self.fields['class_section'].queryset = ClassSection.objects.filter(id__in=allowed_section_ids, is_active=True)
            self.fields['subject'].queryset = Subject.objects.filter(id__in=allowed_subject_ids, is_active=True)

    def clean(self):
        cleaned_data = super().clean()
        class_section = cleaned_data.get('class_section')
        subject = cleaned_data.get('subject')
        date = cleaned_data.get('date')
        period = cleaned_data.get('period_number')

        if class_section and subject and date and period:
            # Verify lecturer is authorized for this pairing
            if self.lecturer and not self.lecturer.user.is_administrator:
                is_assigned = SubjectAssignment.objects.filter(
                    lecturer=self.lecturer,
                    subject=subject,
                    class_section=class_section,
                    is_active=True
                ).exists()
                if not is_assigned:
                    raise ValidationError("You are not authorized to conduct sessions for this subject/section combination.")

            # Duplicate session check
            query = ClassSession.objects.filter(
                class_section=class_section,
                subject=subject,
                date=date,
                period_number=period
            )
            if self.instance.pk:
                query = query.exclude(pk=self.instance.pk)
            if query.exists():
                raise ValidationError(f"A session for {subject.code} in {class_section.display_name} on {date} (Slot {period}) has already been recorded.")

        return cleaned_data


class AttendanceCorrectionRequestForm(forms.ModelForm):
    """
    Form for lecturers to request post-submission attendance corrections requiring HOD approval.
    """
    class Meta:
        model = AttendanceCorrectionRequest
        fields = ['requested_status', 'reason']
        widgets = {
            'requested_status': forms.Select(attrs={'class': 'form-select'}),
            'reason': forms.Textarea(attrs={
                'class': 'form-control',
                'rows': 3,
                'placeholder': 'Detailed justification explaining why attendance is being corrected...'
            }),
        }

    def clean_reason(self):
        reason = self.cleaned_data.get('reason', '').strip()
        if len(reason) < 10:
            raise ValidationError("Please provide a thorough justification of at least 10 characters.")
        return reason


class HODCorrectionReviewForm(forms.Form):
    """
    Form for HOD to approve or reject attendance correction requests.
    """
    DECISION_CHOICES = [
        ('APPROVE', 'Approve Correction'),
        ('REJECT', 'Reject Correction'),
    ]
    decision = forms.ChoiceField(
        choices=DECISION_CHOICES,
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'})
    )
    comments = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Optional review comments for the audit log...'}),
        label="HOD Review Comments"
    )


class AttendancePolicyForm(forms.ModelForm):
    """
    Form for configuring departmental attendance calculation policy and thresholds.
    """
    class Meta:
        model = AttendancePolicy
        fields = [
            'min_attendance_pct', 'od_calculation_rule', 'medical_calculation_rule',
            'healthy_threshold', 'warning_threshold', 'is_active'
        ]
        widgets = {
            'min_attendance_pct': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': 50, 'max': 100}),
            'od_calculation_rule': forms.Select(attrs={'class': 'form-select'}),
            'medical_calculation_rule': forms.Select(attrs={'class': 'form-select'}),
            'healthy_threshold': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': 50, 'max': 100}),
            'warning_threshold': forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': 40, 'max': 90}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
