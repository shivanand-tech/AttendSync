from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from .models import (
    BenefitCategory,
    BenefitTicket,
    TicketDocument,
    DeadlineRuleType,
    BenefitCategoryType,
)
from academic.models import Subject


class BenefitApplicationForm(forms.ModelForm):
    """
    Form for students to apply for On-Duty (OD), Medical, or event attendance benefits.
    Validates date ranges, required documents, and conditional late submission reasons.
    """
    primary_document = forms.FileField(
        required=True,
        help_text="Upload certificate, doctor letter, hospital discharge, or event brochure (PDF, PNG, JPG, max 5MB).",
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.pdf,.png,.jpg,.jpeg'})
    )
    document_type = forms.ChoiceField(
        choices=TicketDocument.DOCUMENT_TYPES,
        initial='CERTIFICATE',
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    is_late = forms.BooleanField(
        required=False,
        widget=forms.HiddenInput()
    )

    class Meta:
        model = BenefitTicket
        fields = [
            'linked_event',
            'category',
            'title',
            'organization_or_institution',
            'description',
            'start_date',
            'end_date',
            'periods_affected',
            'affected_subjects',
            'student_comments',
            'late_submission_reason',
            'declaration_confirmed',
        ]
        widgets = {
            'linked_event': forms.Select(attrs={'class': 'form-select'}),
            'category': forms.Select(attrs={'class': 'form-select'}),
            'title': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Smart India Hackathon 2026 Finals'}),
            'organization_or_institution': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. AICTE / IIT Bombay / Manipal Hospital'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Explain event context, participation, or medical condition...'}),
            'start_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'end_date': forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
            'periods_affected': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. All Day, or Periods 1-3'}),
            'affected_subjects': forms.CheckboxSelectMultiple(),
            'student_comments': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Any additional remarks or notes for reviewers...'}),
            'late_submission_reason': forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'If submitting past the allowed deadline, state why emergency/late exception is requested.'}),
            'declaration_confirmed': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        student = kwargs.pop('student', None)
        super().__init__(*args, **kwargs)

        from events.models import Event, EventApprovalStatus
        self.fields['linked_event'].queryset = Event.objects.filter(
            approval_status=EventApprovalStatus.APPROVED
        ).order_by('-start_date')
        self.fields['linked_event'].required = False
        self.fields['linked_event'].empty_label = "-- Select Registered Event (or enter manual event below) --"

        if student:
            # Filter categories available to student's department or college-wide
            self.fields['category'].queryset = BenefitCategory.objects.filter(
                is_active=True
            ).filter(
                department__in=[student.department, None]
            )
            # Filter affected subjects to student's semester and department
            self.fields['affected_subjects'].queryset = Subject.objects.filter(
                department=student.department,
                semester=student.semester,
                is_active=True
            )

    def clean_primary_document(self):
        doc = self.cleaned_data.get('primary_document')
        if doc:
            ext = doc.name.split('.')[-1].lower()
            if ext not in ['pdf', 'png', 'jpg', 'jpeg']:
                raise ValidationError("Only .pdf, .png, .jpg, and .jpeg files are permitted.")
            if doc.size > 5 * 1024 * 1024:
                raise ValidationError("File size exceeds 5MB limit.")
        return doc

    def clean(self):
        cleaned_data = super().clean()
        start = cleaned_data.get('start_date')
        end = cleaned_data.get('end_date')
        category = cleaned_data.get('category')
        decl = cleaned_data.get('declaration_confirmed')
        late_reason = cleaned_data.get('late_submission_reason')

        if not decl:
            self.add_error('declaration_confirmed', "You must check the declaration box before submitting.")

        if start and end and start > end:
            self.add_error('end_date', "End date cannot be earlier than start date.")

        if start and end and category:
            # Check deadline
            from .services.ticket_service import calculate_deadline
            deadline = calculate_deadline(category, start, end)
            if timezone.now() > deadline:
                cleaned_data['is_late'] = True
                if not late_reason or not late_reason.strip():
                    self.add_error(
                        'late_submission_reason',
                        f"The deadline for this category was {deadline.strftime('%Y-%m-%d')}. A detailed reason is required for exception review."
                    )

        return cleaned_data


class ClarificationResponseForm(forms.Form):
    """
    Form for students to respond to reviewer clarification requests.
    """
    clarification_notes = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Provide the requested details or answers...'}),
        required=True,
        help_text="Detailed clarification response."
    )
    additional_document = forms.FileField(
        required=False,
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.pdf,.png,.jpg,.jpeg'}),
        help_text="Optional updated proof, certificate, or doctor note (max 5MB)."
    )

    def clean_additional_document(self):
        doc = self.cleaned_data.get('additional_document')
        if doc:
            ext = doc.name.split('.')[-1].lower()
            if ext not in ['pdf', 'png', 'jpg', 'jpeg']:
                raise ValidationError("Only .pdf, .png, .jpg, and .jpeg files are permitted.")
            if doc.size > 5 * 1024 * 1024:
                raise ValidationError("File size exceeds 5MB limit.")
        return doc


class LecturerReviewForm(forms.Form):
    """
    Form for lecturers to verify student claims for their subjects.
    """
    RECOMMENDATION_CHOICES = [
        ('RECOMMENDED', 'Recommend for Approval (Attendance verified)'),
        ('NOT_RECOMMENDED', 'Do Not Recommend (Invalid claim / discrepancy)'),
        ('NEEDS_INFO', 'Request Clarification / More Proof from Student'),
    ]

    recommendation = forms.ChoiceField(
        choices=RECOMMENDATION_CHOICES,
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'})
    )
    comments = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Comments, verification remarks, or clarification needed...'}),
        required=True
    )


class HODDecisionForm(forms.Form):
    """
    Form for HOD to approve, reject, or request clarification on tickets.
    """
    DECISION_CHOICES = [
        ('APPROVED', 'Approve Benefit & Apply Attendance Credit'),
        ('REJECTED', 'Reject Application'),
        ('EXCEPTION_APPROVED', 'Approve under Special Exception (Late/Emergency)'),
        ('CLARIFICATION_REQUIRED', 'Request Further Clarification from Student'),
    ]

    decision = forms.ChoiceField(
        choices=DECISION_CHOICES,
        widget=forms.RadioSelect(attrs={'class': 'form-check-input'})
    )
    reason = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Mandatory decision justification or directions...'}),
        required=True
    )
    grant_exception = forms.BooleanField(
        required=False,
        widget=forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        help_text="Explicitly grant policy exception for late or unusual submission."
    )


class TicketAppealForm(forms.Form):
    """
    Form for students to appeal a rejected ticket.
    """
    appeal_reason = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 4, 'placeholder': 'Explain why the rejection should be reconsidered by the HOD...'}),
        required=True
    )
    appeal_document = forms.FileField(
        required=False,
        widget=forms.ClearableFileInput(attrs={'class': 'form-control', 'accept': '.pdf,.png,.jpg,.jpeg'}),
        help_text="Optional new supporting evidence or proof (max 5MB)."
    )

    def clean_appeal_document(self):
        doc = self.cleaned_data.get('appeal_document')
        if doc:
            ext = doc.name.split('.')[-1].lower()
            if ext not in ['pdf', 'png', 'jpg', 'jpeg']:
                raise ValidationError("Only .pdf, .png, .jpg, and .jpeg files are permitted.")
            if doc.size > 5 * 1024 * 1024:
                raise ValidationError("File size exceeds 5MB limit.")
        return doc


class BenefitCategoryForm(forms.ModelForm):
    """
    Form for HOD/Admin to manage benefit categories and policy deadlines.
    """
    class Meta:
        model = BenefitCategory
        fields = [
            'name',
            'code',
            'category_type',
            'description',
            'standard_deadline_days',
            'deadline_rule',
            'requires_lecturer_verification',
            'requires_document_upload',
            'max_days_allowed_per_semester',
            'allow_late_submission_with_exception',
            'is_active',
        ]
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control'}),
            'code': forms.TextInput(attrs={'class': 'form-control'}),
            'category_type': forms.Select(attrs={'class': 'form-select'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
            'standard_deadline_days': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'deadline_rule': forms.Select(attrs={'class': 'form-select'}),
            'requires_lecturer_verification': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'requires_document_upload': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'max_days_allowed_per_semester': forms.NumberInput(attrs={'class': 'form-control', 'min': 1}),
            'allow_late_submission_with_exception': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }
