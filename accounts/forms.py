from django import forms
from django.contrib.auth import authenticate, password_validation
from django.core.exceptions import ValidationError
from .models import AccountApprovalStatus, User, UserRole
from core.models import Department


class LoginForm(forms.Form):
    """
    AttendSync Secure Login Form.
    """
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Enter USN, Faculty ID, or Username',
            'autocomplete': 'username',
            'autofocus': 'autofocus',
            'id': 'id_username',
        }),
        label="Username / USN / Faculty ID"
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={
            'class': 'form-control form-control-lg',
            'placeholder': 'Enter your password',
            'autocomplete': 'current-password',
            'id': 'id_password',
        }),
        label="Password"
    )
    remember_me = forms.BooleanField(
        required=False,
        initial=False,
        widget=forms.CheckboxInput(attrs={
            'class': 'form-check-input',
            'id': 'id_remember_me',
        }),
        label="Remember this device"
    )


class UserCreationForm(forms.ModelForm):
    """
    Admin form for registering college members with strict role validation.
    """
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Enter initial password'}),
        help_text="Minimum 8 characters with numbers/symbols recommended.",
        label="Initial Password"
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Confirm initial password'}),
        label="Confirm Password"
    )

    class Meta:
        model = User
        fields = [
            'username', 'full_name', 'email', 'role',
            'department', 'usn', 'faculty_id', 'approval_status', 'is_active'
        ]
        widgets = {
            'username': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g. 1CS21CS045 or FAC-CSE-101'}),
            'full_name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Full legal name'}),
            'email': forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'name@college.edu'}),
            'role': forms.Select(attrs={'class': 'form-select'}),
            'department': forms.Select(attrs={'class': 'form-select'}),
            'usn': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'University Seat Number (Students only)'}),
            'faculty_id': forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Employee ID (Faculty/Staff only)'}),
            'approval_status': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['approval_status'].required = False
        self.fields['approval_status'].initial = AccountApprovalStatus.PENDING

    def clean_username(self):
        username = self.cleaned_data.get('username', '').strip()
        if User.objects.filter(username__iexact=username).exists():
            raise ValidationError("A user with this username already exists.")
        return username

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get('role')
        usn = (cleaned_data.get('usn') or '').strip().upper()
        faculty_id = (cleaned_data.get('faculty_id') or '').strip().upper()
        department = cleaned_data.get('department')
        password = cleaned_data.get('password')
        confirm_password = cleaned_data.get('confirm_password')

        if password and confirm_password:
            if password != confirm_password:
                self.add_error('confirm_password', "Passwords do not match.")
            else:
                try:
                    password_validation.validate_password(password)
                except ValidationError as error:
                    self.add_error('password', error)

        # Role-specific business validation
        if role == UserRole.STUDENT:
            if not usn:
                self.add_error('usn', "USN is mandatory for Student accounts.")
            elif User.objects.filter(usn=usn).exists():
                self.add_error('usn', "A student with this USN already exists.")
            if faculty_id:
                self.add_error('faculty_id', "Students cannot have a Faculty ID.")
            if not department:
                self.add_error('department', "Department is mandatory for Students.")

        elif role in [UserRole.LECTURER, UserRole.HOD, UserRole.UG_COORDINATOR, UserRole.EVENT_COORDINATOR]:
            if not faculty_id:
                self.add_error('faculty_id', "Faculty ID is mandatory for this role.")
            elif User.objects.filter(faculty_id=faculty_id).exists():
                self.add_error('faculty_id', "A faculty member with this Faculty ID already exists.")
            if usn:
                self.add_error('usn', "Faculty/staff members cannot have a USN.")
            if not department:
                self.add_error('department', "Department is mandatory for Faculty members.")

        elif role == UserRole.ADMIN:
            if usn:
                self.add_error('usn', "Administrators cannot have a USN.")

        cleaned_data['usn'] = usn if usn else None
        cleaned_data['faculty_id'] = faculty_id if faculty_id else None
        return cleaned_data

    def save(self, commit=True):
        user = super().save(commit=False)
        user.set_password(self.cleaned_data['password'])
        if not self.cleaned_data.get('approval_status'):
            user.approval_status = (
                AccountApprovalStatus.PENDING
                if user.role == UserRole.STUDENT
                else AccountApprovalStatus.APPROVED
            )
        if commit:
            user.save()
        return user


class UserEditForm(forms.ModelForm):
    """
    Admin form for editing user profile and metadata.
    """
    class Meta:
        model = User
        fields = [
            'full_name', 'email', 'role',
            'department', 'usn', 'faculty_id', 'approval_status', 'is_active'
        ]
        widgets = {
            'full_name': forms.TextInput(attrs={'class': 'form-control'}),
            'email': forms.EmailInput(attrs={'class': 'form-control'}),
            'role': forms.Select(attrs={'class': 'form-select'}),
            'department': forms.Select(attrs={'class': 'form-select'}),
            'usn': forms.TextInput(attrs={'class': 'form-control'}),
            'faculty_id': forms.TextInput(attrs={'class': 'form-control'}),
            'approval_status': forms.Select(attrs={'class': 'form-select'}),
            'is_active': forms.CheckboxInput(attrs={'class': 'form-check-input'}),
        }

    def clean(self):
        cleaned_data = super().clean()
        role = cleaned_data.get('role')
        usn = (cleaned_data.get('usn') or '').strip().upper()
        faculty_id = (cleaned_data.get('faculty_id') or '').strip().upper()
        department = cleaned_data.get('department')

        if role == UserRole.STUDENT:
            if not usn:
                self.add_error('usn', "USN is mandatory for Student accounts.")
            elif User.objects.filter(usn=usn).exclude(pk=self.instance.pk).exists():
                self.add_error('usn', "A student with this USN already exists.")
            if faculty_id:
                self.add_error('faculty_id', "Students cannot have a Faculty ID.")
            if not department:
                self.add_error('department', "Department is mandatory for Students.")

        elif role in [UserRole.LECTURER, UserRole.HOD, UserRole.UG_COORDINATOR, UserRole.EVENT_COORDINATOR]:
            if not faculty_id:
                self.add_error('faculty_id', "Faculty ID is mandatory for this role.")
            elif User.objects.filter(faculty_id=faculty_id).exclude(pk=self.instance.pk).exists():
                self.add_error('faculty_id', "A staff member with this Faculty ID already exists.")
            if usn:
                self.add_error('usn', "Faculty members cannot have a USN.")
            if not department:
                self.add_error('department', "Department is mandatory for Faculty members.")

        elif role == UserRole.ADMIN:
            if usn:
                self.add_error('usn', "Administrators cannot have a USN.")

        cleaned_data['usn'] = usn if usn else None
        cleaned_data['faculty_id'] = faculty_id if faculty_id else None
        return cleaned_data


class AdminPasswordResetForm(forms.Form):
    """
    Form for authorized administrators to reset user passwords securely.
    """
    new_password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Enter new secure password'}),
        label="New Password"
    )
    confirm_password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Confirm new password'}),
        label="Confirm New Password"
    )

    def clean(self):
        cleaned_data = super().clean()
        p1 = cleaned_data.get('new_password')
        p2 = cleaned_data.get('confirm_password')
        if p1 and p2:
            if p1 != p2:
                self.add_error('confirm_password', "Passwords do not match.")
            else:
                try:
                    password_validation.validate_password(p1)
                except ValidationError as err:
                    self.add_error('new_password', err)
        return cleaned_data

