from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.db import models


class UserRole(models.TextChoices):
    STUDENT = 'STUDENT', 'Student'
    LECTURER = 'LECTURER', 'Lecturer'
    EVENT_COORDINATOR = 'EVENT_COORDINATOR', 'Event Coordinator'
    HOD = 'HOD', 'Head of Department (HOD)'
    UG_COORDINATOR = 'UG_COORDINATOR', 'UG Coordinator'
    ADMIN = 'ADMIN', 'System Administrator'


class User(AbstractUser):
    """
    AttendSync Custom User Model.
    Supports students, lecturers, coordinators, HODs, and administrators with strict role differentiation.
    """
    full_name = models.CharField(max_length=255, blank=True, default="")
    role = models.CharField(
        max_length=30,
        choices=UserRole.choices,
        default=UserRole.STUDENT,
        db_index=True,
        help_text="Primary system role controlling access levels"
    )
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='users',
        help_text="Academic department association"
    )
    usn = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        unique=True,
        db_index=True,
        help_text="University Seat Number for Students"
    )
    faculty_id = models.CharField(
        max_length=50,
        blank=True,
        null=True,
        unique=True,
        db_index=True,
        help_text="Faculty/Staff Employee ID for Faculty & Staff"
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['username']
        verbose_name = 'User'
        verbose_name_plural = 'Users'

    def clean(self):
        super().clean()
        # Normalization
        if self.usn:
            self.usn = self.usn.strip().upper()
        if self.faculty_id:
            self.faculty_id = self.faculty_id.strip().upper()

        # Role-based validation
        if self.role == UserRole.STUDENT:
            if self.faculty_id:
                raise ValidationError({'faculty_id': 'Students cannot have a Faculty ID assigned.'})
        elif self.role in [UserRole.LECTURER, UserRole.HOD, UserRole.UG_COORDINATOR, UserRole.EVENT_COORDINATOR]:
            if self.usn:
                raise ValidationError({'usn': 'Faculty and coordinators cannot have a Student USN assigned.'})

    def save(self, *args, **kwargs):
        self.clean()
        if not self.full_name and (self.first_name or self.last_name):
            self.full_name = f"{self.first_name} {self.last_name}".strip()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return self.full_name or self.username

    @property
    def is_student(self):
        return self.role == UserRole.STUDENT

    @property
    def is_lecturer(self):
        return self.role == UserRole.LECTURER

    @property
    def is_event_coordinator(self):
        return self.role == UserRole.EVENT_COORDINATOR

    @property
    def is_hod(self):
        return self.role == UserRole.HOD

    @property
    def is_ug_coordinator(self):
        return self.role == UserRole.UG_COORDINATOR

    @property
    def is_department_authority(self):
        return self.role in [UserRole.HOD, UserRole.UG_COORDINATOR]

    @property
    def is_administrator(self):
        return self.role == UserRole.ADMIN or self.is_superuser

    @property
    def primary_identifier(self):
        if self.is_student and self.usn:
            return self.usn
        if self.faculty_id:
            return self.faculty_id
        return self.username

    def __str__(self):
        role_tag = self.get_role_display()
        ident = self.primary_identifier
        return f"{self.display_name} ({ident}) - [{role_tag}]"
