import re
from django import forms
from django.core.exceptions import ValidationError
from core.models import Department
from accounts.models import AccountApprovalStatus, User, UserRole
from .models import (
    ClassSection, StudentProfile, LecturerProfile,
    Subject, SubjectAssignment, EnrollmentStatus, ImportType
)


class StudentProfileForm(forms.ModelForm):
    """
    Form for creating and editing Student Profiles.
    """
    create_portal_user = forms.BooleanField(
        required=False,
        initial=True,
        label="Provision Portal Login Account",
        help_text="Automatically create a login account with default credentials (USN as username)."
    )
    authorize_portal_user = forms.BooleanField(
        required=False,
        initial=False,
        label="Authorize Portal Access Immediately",
        help_text="Leave unchecked to require explicit approval before the student can access the portal."
    )

    class Meta:
        model = StudentProfile
        fields = [
            'usn', 'full_name', 'email', 'phone',
            'department', 'class_section', 'enrollment_status', 'is_active'
        ]
        widgets = {
            'usn': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 1CS21CS045'}),
            'full_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Full legal student name'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'student@college.edu'}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+91 9876543210'}),
            'department': forms.Select(attrs={'class': 'form-select'}),
            'class_section': forms.Select(attrs={'class': 'form-select'}),
            'enrollment_status': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_usn(self):
        usn = self.cleaned_data.get('usn', '').strip().upper()
        if not re.match(r'^[A-Z0-9]{5,20}$', usn):
            raise ValidationError("USN must contain 5 to 20 alphanumeric characters.")

        query = StudentProfile.objects.filter(usn__iexact=usn)
        if self.instance.pk:
            query = query.exclude(pk=self.instance.pk)
        if query.exists():
            raise ValidationError("A student profile with this USN already exists.")
        return usn

    def save(self, commit=True):
        student = super().save(commit=False)
        student.usn = self.cleaned_data['usn']
        if commit:
            student.save()
            # If requested, link or create portal User account
            if self.cleaned_data.get('create_portal_user') and not student.user:
                auth_status = (
                    AccountApprovalStatus.APPROVED
                    if self.cleaned_data.get('authorize_portal_user')
                    else AccountApprovalStatus.PENDING
                )
                portal_user, created = User.objects.get_or_create(
                    username=student.usn,
                    defaults={
                        'full_name': student.full_name,
                        'email': student.email,
                        'role': UserRole.STUDENT,
                        'department': student.department,
                        'usn': student.usn,
                        'is_active': student.is_active,
                        'approval_status': auth_status,
                    }
                )
                if created:
                    portal_user.set_password(f"Pass@{student.usn[:4]}123")
                    portal_user.save()
                student.user = portal_user
                student.save(update_fields=['user'])
        return student


class LecturerProfileForm(forms.ModelForm):
    """
    Form for creating and editing Faculty Profiles.
    """
    class Meta:
        model = LecturerProfile
        fields = [
            'faculty_id', 'full_name', 'email', 'phone',
            'department', 'designation', 'is_active'
        ]
        widgets = {
            'faculty_id': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. FAC-CSE-102'}),
            'full_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Prof. Dr. Name'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'faculty@college.edu'}),
            'phone': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+91 9845012345'}),
            'department': forms.Select(attrs={'class': 'form-select'}),
            'designation': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. Associate Professor'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean_faculty_id(self):
        faculty_id = self.cleaned_data.get('faculty_id', '').strip().upper()
        query = LecturerProfile.objects.filter(faculty_id__iexact=faculty_id)
        if self.instance.pk:
            query = query.exclude(pk=self.instance.pk)
        if query.exists():
            raise ValidationError("A faculty profile with this Faculty ID already exists.")
        return faculty_id


class SubjectForm(forms.ModelForm):
    """
    Form for Curricular Subjects.
    """
    class Meta:
        model = Subject
        fields = ['code', 'name', 'credits', 'semester', 'department', 'is_active']
        widgets = {
            'code': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. CS501'}),
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Full Subject Name'}),
            'credits': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 10}),
            'semester': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 8}),
            'department': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        code = (cleaned_data.get('code') or '').strip().upper()
        department = cleaned_data.get('department')
        if code and department:
            query = Subject.objects.filter(code__iexact=code, department=department)
            if self.instance.pk:
                query = query.exclude(pk=self.instance.pk)
            if query.exists():
                self.add_error('code', f"Subject '{code}' already exists in {department.code}.")
        cleaned_data['code'] = code
        return cleaned_data


class ClassSectionForm(forms.ModelForm):
    """
    Form for Classes & Sections.
    """
    class Meta:
        model = ClassSection
        fields = ['department', 'semester', 'section', 'academic_year', 'is_active']
        widgets = {
            'department': forms.Select(attrs={'class': 'form-select'}),
            'semester': forms.NumberInput(attrs={'class': 'form-control', 'min': 1, 'max': 8}),
            'section': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'A'}),
            'academic_year': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '2025-2026'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        dept = cleaned_data.get('department')
        sem = cleaned_data.get('semester')
        sec = (cleaned_data.get('section') or '').strip().upper()
        ay = (cleaned_data.get('academic_year') or '').strip()

        if dept and sem and sec and ay:
            query = ClassSection.objects.filter(
                department=dept, semester=sem, section__iexact=sec, academic_year=ay
            )
            if self.instance.pk:
                query = query.exclude(pk=self.instance.pk)
            if query.exists():
                self.add_error('section', f"Section {sec} for Sem {sem} in {dept.code} ({ay}) already exists.")
        cleaned_data['section'] = sec
        cleaned_data['academic_year'] = ay
        return cleaned_data


class SubjectAssignmentForm(forms.ModelForm):
    """
    Form for assigning Faculty to Subjects in Class Sections.
    """
    class Meta:
        model = SubjectAssignment
        fields = ['lecturer', 'subject', 'class_section', 'academic_year', 'is_active']
        widgets = {
            'lecturer': forms.Select(attrs={'class': 'form-select'}),
            'subject': forms.Select(attrs={'class': 'form-select'}),
            'class_section': forms.Select(attrs={'class': 'form-select'}),
            'academic_year': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '2025-2026'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        subject = cleaned_data.get('subject')
        class_section = cleaned_data.get('class_section')
        ay = (cleaned_data.get('academic_year') or '').strip()

        if subject and class_section:
            if subject.semester != class_section.semester:
                self.add_error(
                    'subject',
                    f"Subject semester ({subject.semester}) does not match section semester ({class_section.semester})."
                )
            query = SubjectAssignment.objects.filter(
                subject=subject, class_section=class_section, academic_year=ay
            )
            if self.instance.pk:
                query = query.exclude(pk=self.instance.pk)
            if query.exists():
                self.add_error('subject', "This subject is already assigned to this section for this academic year.")
        return cleaned_data


class BulkImportUploadForm(forms.Form):
    """
    Upload form for bulk Excel import with file type and size validation.
    """
    import_type = forms.ChoiceField(
        choices=ImportType.choices,
        widget=forms.Select(attrs={'class': 'form-select'})
    )
    file = forms.FileField(
        widget=forms.FileInput(attrs={'class': 'form-control', 'accept': '.xlsx'}),
        help_text="Upload .xlsx format file (Max 5MB). Use official downloaded template."
    )

    def clean_file(self):
        upload = self.cleaned_data['file']
        if not upload.name.lower().endswith('.xlsx'):
            raise ValidationError("Only .xlsx Excel files are supported.")
        if upload.size > 5 * 1024 * 1024:
            raise ValidationError("File size must not exceed 5MB.")
        return upload
