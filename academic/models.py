from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models


class ClassSection(models.Model):
    """
    Academic Class / Section (e.g. Department of CSE, Semester 5, Section A, 2025-2026).
    """
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.CASCADE,
        related_name='class_sections'
    )
    semester = models.PositiveSmallIntegerField(default=1, help_text="Semester number (1-8)")
    section = models.CharField(max_length=10, default='A', help_text="Section name e.g. A, B, C")
    academic_year = models.CharField(max_length=20, default='2025-2026', help_text="e.g. 2025-2026")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['department', 'semester', 'section']
        unique_together = ('department', 'semester', 'section', 'academic_year')
        verbose_name = 'Class Section'
        verbose_name_plural = 'Class Sections'

    def clean(self):
        if self.section:
            self.section = self.section.strip().upper()
        if self.semester < 1 or self.semester > 8:
            raise ValidationError({'semester': 'Semester must be between 1 and 8.'})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        dept_code = self.department.code if self.department else "GEN"
        return f"{dept_code} - Sem {self.semester} - Sec {self.section} ({self.academic_year})"

    def __str__(self):
        return self.display_name


class EnrollmentStatus(models.TextChoices):
    ENROLLED = 'ENROLLED', 'Enrolled (Active)'
    SUSPENDED = 'SUSPENDED', 'Suspended'
    ALUMNI = 'ALUMNI', 'Alumni (Graduated)'
    DROPOUT = 'DROPOUT', 'Discontinued / Dropout'


class StudentProfile(models.Model):
    """
    Comprehensive student academic profile.
    Can link to a portal User account or exist as an institutional record.
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='student_profile'
    )
    usn = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        help_text="University Seat Number (USN)"
    )
    full_name = models.CharField(max_length=255)
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=25, blank=True, default="")
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        related_name='students'
    )
    class_section = models.ForeignKey(
        ClassSection,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='students'
    )
    semester = models.PositiveSmallIntegerField(default=1)
    section = models.CharField(max_length=10, default='A')
    academic_year = models.CharField(max_length=20, default='2025-2026')
    enrollment_status = models.CharField(
        max_length=20,
        choices=EnrollmentStatus.choices,
        default=EnrollmentStatus.ENROLLED
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['usn']
        verbose_name = 'Student Profile'
        verbose_name_plural = 'Student Profiles'

    def clean(self):
        if self.usn:
            self.usn = self.usn.strip().upper()
        if self.section:
            self.section = self.section.strip().upper()
        if self.semester < 1 or self.semester > 8:
            raise ValidationError({'semester': 'Semester must be between 1 and 8.'})

    def save(self, *args, **kwargs):
        self.clean()
        # Synchronize semester and section from class_section if assigned
        if self.class_section:
            self.semester = self.class_section.semester
            self.section = self.class_section.section
            self.academic_year = self.class_section.academic_year
            if not self.department_id:
                self.department = self.class_section.department
        super().save(*args, **kwargs)

    def __str__(self):
        dept_code = self.department.code if self.department else ""
        return f"{self.full_name} ({self.usn}) [{dept_code} - Sem {self.semester}{self.section}]"


class LecturerProfile(models.Model):
    """
    Comprehensive faculty academic profile.
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='lecturer_profile'
    )
    faculty_id = models.CharField(
        max_length=50,
        unique=True,
        db_index=True,
        help_text="Institutional Faculty Employee ID"
    )
    full_name = models.CharField(max_length=255)
    email = models.EmailField(blank=True, default="")
    phone = models.CharField(max_length=25, blank=True, default="")
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        related_name='lecturers'
    )
    designation = models.CharField(max_length=100, default='Assistant Professor')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['faculty_id']
        verbose_name = 'Lecturer Profile'
        verbose_name_plural = 'Lecturer Profiles'

    def clean(self):
        if self.faculty_id:
            self.faculty_id = self.faculty_id.strip().upper()

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        dept_code = self.department.code if self.department else ""
        return f"{self.full_name} ({self.faculty_id}) [{dept_code}]"


class Subject(models.Model):
    """
    Curricular Subject / Course (e.g. CS501 Database Management Systems).
    """
    code = models.CharField(
        max_length=25,
        db_index=True,
        help_text="Course Code, e.g. CS501"
    )
    name = models.CharField(max_length=255, help_text="Official Course Title")
    credits = models.PositiveSmallIntegerField(default=4)
    semester = models.PositiveSmallIntegerField(default=1, help_text="Curriculum Semester (1-8)")
    department = models.ForeignKey(
        'core.Department',
        on_delete=models.PROTECT,
        related_name='subjects'
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['department', 'semester', 'code']
        unique_together = ('code', 'department')
        verbose_name = 'Subject'
        verbose_name_plural = 'Subjects'

    def clean(self):
        if self.code:
            self.code = self.code.strip().upper()
        if self.semester < 1 or self.semester > 8:
            raise ValidationError({'semester': 'Semester must be between 1 and 8.'})

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    @property
    def display_name(self):
        return f"{self.code} - {self.name}"

    def __str__(self):
        return f"{self.code} - {self.name} (Sem {self.semester})"


class SubjectAssignment(models.Model):
    """
    Assignment of a faculty lecturer to teach a specific Subject to a ClassSection.
    Guarantees lecturers only access their assigned subjects and sections.
    """
    lecturer = models.ForeignKey(
        LecturerProfile,
        on_delete=models.CASCADE,
        related_name='assignments'
    )
    subject = models.ForeignKey(
        Subject,
        on_delete=models.CASCADE,
        related_name='assignments'
    )
    class_section = models.ForeignKey(
        ClassSection,
        on_delete=models.CASCADE,
        related_name='assignments'
    )
    academic_year = models.CharField(max_length=20, default='2025-2026')
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_assignments'
    )
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-academic_year', 'subject', 'class_section']
        unique_together = ('subject', 'class_section', 'academic_year')
        verbose_name = 'Subject Assignment'
        verbose_name_plural = 'Subject Assignments'

    def clean(self):
        # Validate that subject semester matches class_section semester safely
        try:
            if self.subject_id and self.class_section_id:
                if self.subject and self.class_section:
                    if self.subject.semester != self.class_section.semester:
                        raise ValidationError({
                            'subject': f"Subject semester ({self.subject.semester}) does not match section semester ({self.class_section.semester})."
                        })
        except (models.ObjectDoesNotExist, AttributeError):
            pass

    def save(self, *args, **kwargs):
        self.clean()
        if self.class_section:
            self.academic_year = self.class_section.academic_year
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.lecturer.full_name} -> {self.subject.code} ({self.class_section.display_name})"


class ImportType(models.TextChoices):
    STUDENTS = 'STUDENTS', 'Student Profiles'
    LECTURERS = 'LECTURERS', 'Lecturer Profiles'
    SUBJECTS = 'SUBJECTS', 'Subjects'
    ASSIGNMENTS = 'ASSIGNMENTS', 'Subject Assignments'


class ImportBatch(models.Model):
    """
    Audit and tracking record for bulk Excel spreadsheet imports.
    """
    batch_id = models.CharField(max_length=60, unique=True, db_index=True)
    import_type = models.CharField(max_length=30, choices=ImportType.choices)
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True
    )
    file_name = models.CharField(max_length=255)
    total_rows = models.PositiveIntegerField(default=0)
    successful_rows = models.PositiveIntegerField(default=0)
    failed_rows = models.PositiveIntegerField(default=0)
    summary = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'Import Batch'
        verbose_name_plural = 'Import Batches'

    def __str__(self):
        return f"[{self.batch_id}] {self.get_import_type_display()} ({self.successful_rows}/{self.total_rows} success)"
