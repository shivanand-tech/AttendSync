from django.contrib import admin
from .models import (
    ClassSection, StudentProfile, LecturerProfile,
    Subject, SubjectAssignment, ImportBatch
)


@admin.register(StudentProfile)
class StudentProfileAdmin(admin.ModelAdmin):
    list_display = ('usn', 'full_name', 'department', 'semester', 'section', 'enrollment_status', 'is_active')
    search_fields = ('usn', 'full_name', 'email')
    list_filter = ('department', 'semester', 'section', 'enrollment_status', 'is_active')


@admin.register(LecturerProfile)
class LecturerProfileAdmin(admin.ModelAdmin):
    list_display = ('faculty_id', 'full_name', 'department', 'designation', 'is_active')
    search_fields = ('faculty_id', 'full_name', 'email')
    list_filter = ('department', 'is_active')


@admin.register(Subject)
class SubjectAdmin(admin.ModelAdmin):
    list_display = ('code', 'name', 'semester', 'credits', 'department', 'is_active')
    search_fields = ('code', 'name')
    list_filter = ('department', 'semester', 'is_active')


@admin.register(ClassSection)
class ClassSectionAdmin(admin.ModelAdmin):
    list_display = ('display_name', 'department', 'semester', 'section', 'academic_year', 'is_active')
    list_filter = ('department', 'semester', 'academic_year', 'is_active')


@admin.register(SubjectAssignment)
class SubjectAssignmentAdmin(admin.ModelAdmin):
    list_display = ('lecturer', 'subject', 'class_section', 'academic_year', 'is_active')
    list_filter = ('class_section__department', 'academic_year', 'is_active')


@admin.register(ImportBatch)
class ImportBatchAdmin(admin.ModelAdmin):
    list_display = ('batch_id', 'import_type', 'uploaded_by', 'file_name', 'successful_rows', 'total_rows', 'created_at')
    readonly_fields = ('batch_id', 'import_type', 'uploaded_by', 'file_name', 'successful_rows', 'failed_rows', 'total_rows', 'summary', 'created_at')
