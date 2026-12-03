from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from accounts.models import AccountApprovalStatus, User, UserRole
from accounts.permissions import admin_required, hod_required, is_hod_equivalent, lecturer_required, student_required
from core.models import Department
from core.services import log_audit
from .forms import (
    BulkImportUploadForm, ClassSectionForm, LecturerProfileForm,
    StudentProfileForm, SubjectAssignmentForm, SubjectForm
)
from .models import (
    ClassSection, EnrollmentStatus, ImportBatch, ImportType,
    LecturerProfile, StudentProfile, Subject, SubjectAssignment
)
from .services.excel_importer import ExcelImportService


def _check_academic_management_perm(user, target_dept=None):
    """
    Validates whether the user is authorized to manage academic data.
    Admins have institution-wide authority.
    HODs have authority restricted to their assigned department.
    """
    if user.is_administrator:
        return True
    if is_hod_equivalent(user):
        if target_dept and user.department_id != target_dept.id:
            raise PermissionDenied("Departmental authority is restricted to your designated department.")
        return True
    raise PermissionDenied("You do not possess administrative or departmental authorization.")


# ==========================================
# 1. STUDENT MANAGEMENT
# ==========================================

def student_list_view(request):
    """
    Directory of student profiles with filters and search.
    Authorized for Admin and HOD.
    """
    _check_academic_management_perm(request.user)

    search_query = request.GET.get('q', '').strip()
    dept_filter = request.GET.get('department', '').strip()
    sem_filter = request.GET.get('semester', '').strip()
    sec_filter = request.GET.get('section', '').strip()
    status_filter = request.GET.get('status', '').strip()

    students = StudentProfile.objects.select_related('department', 'class_section', 'user').all()

    # Scope restriction for HOD
    if is_hod_equivalent(request.user) and request.user.department:
        students = students.filter(department=request.user.department)
        dept_filter = str(request.user.department.id)

    if search_query:
        students = students.filter(
            Q(usn__icontains=search_query) |
            Q(full_name__icontains=search_query) |
            Q(email__icontains=search_query)
        )

    if dept_filter:
        students = students.filter(department_id=dept_filter)

    if sem_filter:
        students = students.filter(semester=sem_filter)

    if sec_filter:
        students = students.filter(section__iexact=sec_filter)

    if status_filter:
        students = students.filter(enrollment_status=status_filter)

    paginator = Paginator(students, 15)
    page_obj = paginator.get_page(request.GET.get('page'))

    departments = Department.objects.filter(is_active=True)
    if is_hod_equivalent(request.user) and request.user.department:
        departments = departments.filter(id=request.user.department.id)

    return render(request, 'academic/student_list.html', {
        'page_obj': page_obj,
        'departments': departments,
        'search_query': search_query,
        'selected_dept': dept_filter,
        'selected_sem': sem_filter,
        'selected_sec': sec_filter,
        'selected_status': status_filter,
        'statuses': EnrollmentStatus.choices,
        'total_count': paginator.count,
    })


def student_detail_view(request, pk):
    """
    Detailed profile view for an individual student.
    """
    student = get_object_or_404(StudentProfile.objects.select_related('department', 'class_section', 'user'), pk=pk)
    _check_academic_management_perm(request.user, student.department)

    return render(request, 'academic/student_detail.html', {'student': student})


def student_create_view(request):
    """
    Create a new student profile and optionally provision portal account.
    """
    _check_academic_management_perm(request.user)

    if request.method == 'POST':
        form = StudentProfileForm(request.POST)
        if form.is_valid():
            dept = form.cleaned_data['department']
            _check_academic_management_perm(request.user, dept)

            student = form.save()
            log_audit(
                action='STUDENT_PROFILE_CREATED',
                request=request,
                target_model='StudentProfile',
                target_record_id=str(student.id),
                reason=f"Created student profile for {student.usn}",
                metadata={'usn': student.usn, 'department': dept.code}
            )
            messages.success(request, f"Student profile for '{student.full_name}' ({student.usn}) created.")
            return redirect('academic:student_list')
    else:
        initial = {}
        if is_hod_equivalent(request.user) and request.user.department:
            initial['department'] = request.user.department
        form = StudentProfileForm(initial=initial)

    return render(request, 'academic/student_form.html', {'form': form, 'title': 'Create Student Profile'})


def student_edit_view(request, pk):
    """
    Edit an existing student profile.
    """
    student = get_object_or_404(StudentProfile, pk=pk)
    _check_academic_management_perm(request.user, student.department)

    if request.method == 'POST':
        form = StudentProfileForm(request.POST, instance=student)
        if form.is_valid():
            dept = form.cleaned_data['department']
            _check_academic_management_perm(request.user, dept)

            updated_student = form.save()
            log_audit(
                action='STUDENT_PROFILE_UPDATED',
                request=request,
                target_model='StudentProfile',
                target_record_id=str(student.id),
                reason=f"Updated profile for {student.usn}",
                metadata={'usn': student.usn}
            )
            messages.success(request, f"Student profile for '{updated_student.usn}' updated.")
            return redirect('academic:student_detail', pk=student.pk)
    else:
        form = StudentProfileForm(instance=student)

    return render(request, 'academic/student_form.html', {'form': form, 'student': student, 'title': f'Edit Student: {student.usn}'})


def student_toggle_active_view(request, pk):
    """
    Toggle activation status of a student profile.
    """
    student = get_object_or_404(StudentProfile, pk=pk)
    _check_academic_management_perm(request.user, student.department)

    if request.method == 'POST':
        student.is_active = not student.is_active
        student.save()
        if student.user:
            student.user.is_active = student.is_active
            student.user.save(update_fields=['is_active'])

        action = 'STUDENT_ACTIVATED' if student.is_active else 'STUDENT_DEACTIVATED'
        log_audit(
            action=action,
            request=request,
            target_model='StudentProfile',
            target_record_id=str(student.id),
            reason=f"Status changed to {'Active' if student.is_active else 'Inactive'} for {student.usn}",
            metadata={'usn': student.usn, 'is_active': student.is_active}
        )
        status_word = "activated" if student.is_active else "deactivated"
        messages.success(request, f"Student record for '{student.usn}' has been {status_word}.")

    return redirect('academic:student_detail', pk=student.pk)


@student_required
def my_student_profile_view(request):
    """
    Self-service view for logged-in students to view only their own academic profile.
    Renders a clear pending-profile page instead of a 404 if profile linking is incomplete.
    """
    profile = StudentProfile.objects.select_related('department', 'class_section').filter(
        user=request.user
    ).first()
    if not profile:
        return render(request, 'academic/profile_pending.html', {
            'profile_role': 'Student',
            'dashboard_url_name': 'core:student_dashboard',
        })
    return render(request, 'academic/student_detail.html', {'student': profile, 'is_self_view': True})


def student_approve_view(request, pk):
    """
    Authorize a student profile and its linked portal login account.
    Restricted to Admin or HOD/UG Coordinator of the student's department.
    """
    student = get_object_or_404(StudentProfile, pk=pk)
    _check_academic_management_perm(request.user, student.department)

    if request.method == 'POST':
        if student.user and student.user_id == request.user.id:
            messages.error(request, "You cannot authorize your own account.")
            return redirect('academic:student_detail', pk=student.pk)

        student.is_active = True
        student.save(update_fields=['is_active'])
        if student.user:
            student.user.approval_status = AccountApprovalStatus.APPROVED
            student.user.is_active = True
            student.user.approved_by = request.user
            student.user.approved_at = timezone.now()
            student.user.rejection_reason = ""
            student.user.save()

        log_audit(
            action='STUDENT_APPROVED',
            request=request,
            target_model='StudentProfile',
            target_record_id=str(student.id),
            reason=f"Authorized student account for {student.usn}",
            metadata={'usn': student.usn}
        )
        messages.success(request, f"Student '{student.full_name}' ({student.usn}) has been authorized.")
    return redirect('academic:student_detail', pk=student.pk)


def student_reject_view(request, pk):
    """
    Reject a student portal account authorization request.
    Restricted to Admin or HOD/UG Coordinator of the student's department.
    """
    student = get_object_or_404(StudentProfile, pk=pk)
    _check_academic_management_perm(request.user, student.department)

    if request.method == 'POST':
        if student.user and student.user_id == request.user.id:
            messages.error(request, "You cannot reject your own account.")
            return redirect('academic:student_detail', pk=student.pk)

        reason = request.POST.get('rejection_reason', '').strip()[:255] or "Rejected by academic authority."
        student.is_active = False
        student.save(update_fields=['is_active'])
        if student.user:
            student.user.approval_status = AccountApprovalStatus.REJECTED
            student.user.is_active = False
            student.user.rejection_reason = reason
            student.user.save()

        log_audit(
            action='STUDENT_REJECTED',
            request=request,
            target_model='StudentProfile',
            target_record_id=str(student.id),
            reason=f"Rejected student account for {student.usn}: {reason}",
            metadata={'usn': student.usn}
        )
        messages.warning(request, f"Student '{student.usn}' portal authorization has been rejected.")
    return redirect('academic:student_detail', pk=student.pk)


# ==========================================
# 2. LECTURER MANAGEMENT
# ==========================================

def lecturer_list_view(request):
    """
    Directory of faculty profiles with assigned course counts.
    """
    _check_academic_management_perm(request.user)

    search_query = request.GET.get('q', '').strip()
    dept_filter = request.GET.get('department', '').strip()

    lecturers = LecturerProfile.objects.select_related('department', 'user').annotate(
        assigned_subjects_count=Count('assignments', filter=Q(assignments__is_active=True))
    ).all()

    if is_hod_equivalent(request.user) and request.user.department:
        lecturers = lecturers.filter(department=request.user.department)
        dept_filter = str(request.user.department.id)

    if search_query:
        lecturers = lecturers.filter(
            Q(faculty_id__icontains=search_query) |
            Q(full_name__icontains=search_query) |
            Q(email__icontains=search_query)
        )

    if dept_filter:
        lecturers = lecturers.filter(department_id=dept_filter)

    lecturers = lecturers.order_by('faculty_id')
    paginator = Paginator(lecturers, 15)
    page_obj = paginator.get_page(request.GET.get('page'))
    departments = Department.objects.filter(is_active=True)

    return render(request, 'academic/lecturer_list.html', {
        'page_obj': page_obj,
        'departments': departments,
        'search_query': search_query,
        'selected_dept': dept_filter,
        'total_count': paginator.count,
    })


def lecturer_detail_view(request, pk):
    """
    Faculty profile detail with list of active subject assignments.
    """
    lecturer = get_object_or_404(LecturerProfile.objects.select_related('department', 'user'), pk=pk)
    _check_academic_management_perm(request.user, lecturer.department)

    assignments = lecturer.assignments.select_related('subject', 'class_section').all()
    return render(request, 'academic/lecturer_detail.html', {
        'lecturer': lecturer,
        'assignments': assignments,
    })


def lecturer_create_view(request):
    """
    Create a new faculty profile.
    """
    _check_academic_management_perm(request.user)

    if request.method == 'POST':
        form = LecturerProfileForm(request.POST)
        if form.is_valid():
            dept = form.cleaned_data['department']
            _check_academic_management_perm(request.user, dept)

            lecturer = form.save()
            log_audit(
                action='LECTURER_PROFILE_CREATED',
                request=request,
                target_model='LecturerProfile',
                target_record_id=str(lecturer.id),
                reason=f"Created faculty profile for {lecturer.faculty_id}",
                metadata={'faculty_id': lecturer.faculty_id}
            )
            messages.success(request, f"Faculty profile for '{lecturer.full_name}' created.")
            return redirect('academic:lecturer_list')
    else:
        form = LecturerProfileForm()

    return render(request, 'academic/lecturer_form.html', {'form': form, 'title': 'Create Faculty Profile'})


def lecturer_edit_view(request, pk):
    """
    Edit faculty profile details.
    """
    lecturer = get_object_or_404(LecturerProfile, pk=pk)
    _check_academic_management_perm(request.user, lecturer.department)

    if request.method == 'POST':
        form = LecturerProfileForm(request.POST, instance=lecturer)
        if form.is_valid():
            dept = form.cleaned_data['department']
            _check_academic_management_perm(request.user, dept)

            form.save()
            log_audit(
                action='LECTURER_PROFILE_UPDATED',
                request=request,
                target_model='LecturerProfile',
                target_record_id=str(lecturer.id),
                reason=f"Updated faculty profile for {lecturer.faculty_id}",
                metadata={'faculty_id': lecturer.faculty_id}
            )
            messages.success(request, f"Faculty profile for '{lecturer.faculty_id}' updated.")
            return redirect('academic:lecturer_detail', pk=lecturer.pk)
    else:
        form = LecturerProfileForm(instance=lecturer)

    return render(request, 'academic/lecturer_form.html', {'form': form, 'lecturer': lecturer, 'title': f'Edit Faculty: {lecturer.faculty_id}'})


def lecturer_toggle_active_view(request, pk):
    """
    Toggle activation status of a lecturer profile.
    """
    lecturer = get_object_or_404(LecturerProfile, pk=pk)
    _check_academic_management_perm(request.user, lecturer.department)

    if request.method == 'POST':
        lecturer.is_active = not lecturer.is_active
        lecturer.save()
        if lecturer.user:
            lecturer.user.is_active = lecturer.is_active
            lecturer.user.save(update_fields=['is_active'])

        action = 'LECTURER_ACTIVATED' if lecturer.is_active else 'LECTURER_DEACTIVATED'
        log_audit(
            action=action,
            request=request,
            target_model='LecturerProfile',
            target_record_id=str(lecturer.id),
            reason=f"Status changed to {'Active' if lecturer.is_active else 'Inactive'} for {lecturer.faculty_id}",
            metadata={'faculty_id': lecturer.faculty_id, 'is_active': lecturer.is_active}
        )
        status_word = "activated" if lecturer.is_active else "deactivated"
        messages.success(request, f"Faculty record for '{lecturer.faculty_id}' has been {status_word}.")

    return redirect('academic:lecturer_detail', pk=lecturer.pk)


@lecturer_required
def my_lecturer_assignments_view(request):
    """
    Dedicated view for logged-in lecturers to view only their assigned subjects.
    Renders a clear pending-profile page instead of a 404 if profile linking is incomplete.
    """
    lecturer = LecturerProfile.objects.select_related('department').filter(user=request.user).first()
    if not lecturer:
        return render(request, 'academic/profile_pending.html', {
            'profile_role': 'Faculty / Lecturer',
            'dashboard_url_name': 'core:lecturer_dashboard',
        })
    assignments = lecturer.assignments.select_related('subject', 'class_section').filter(is_active=True)

    return render(request, 'academic/lecturer_detail.html', {
        'lecturer': lecturer,
        'assignments': assignments,
        'is_self_view': True,
    })


# ==========================================
# 3. SUBJECT MANAGEMENT
# ==========================================

def subject_list_view(request):
    """
    Curricular subjects list with department and semester filters.
    """
    _check_academic_management_perm(request.user)

    search_query = request.GET.get('q', '').strip()
    dept_filter = request.GET.get('department', '').strip()
    sem_filter = request.GET.get('semester', '').strip()

    subjects = Subject.objects.select_related('department').all()

    if is_hod_equivalent(request.user) and request.user.department:
        subjects = subjects.filter(department=request.user.department)
        dept_filter = str(request.user.department.id)

    if search_query:
        subjects = subjects.filter(
            Q(code__icontains=search_query) |
            Q(name__icontains=search_query)
        )

    if dept_filter:
        subjects = subjects.filter(department_id=dept_filter)

    if sem_filter:
        subjects = subjects.filter(semester=sem_filter)

    paginator = Paginator(subjects, 15)
    page_obj = paginator.get_page(request.GET.get('page'))
    departments = Department.objects.filter(is_active=True)

    return render(request, 'academic/subject_list.html', {
        'page_obj': page_obj,
        'departments': departments,
        'search_query': search_query,
        'selected_dept': dept_filter,
        'selected_sem': sem_filter,
        'total_count': paginator.count,
    })


def subject_create_view(request):
    """
    Create a new subject.
    """
    _check_academic_management_perm(request.user)

    if request.method == 'POST':
        form = SubjectForm(request.POST)
        if form.is_valid():
            dept = form.cleaned_data['department']
            _check_academic_management_perm(request.user, dept)

            subj = form.save()
            log_audit(
                action='SUBJECT_CREATED',
                request=request,
                target_model='Subject',
                target_record_id=str(subj.id),
                reason=f"Created subject {subj.code} ({subj.name})",
                metadata={'code': subj.code, 'department': dept.code}
            )
            messages.success(request, f"Subject '{subj.code}' ({subj.name}) created successfully.")
            return redirect('academic:subject_list')
    else:
        form = SubjectForm()

    return render(request, 'academic/subject_form.html', {'form': form, 'title': 'Create New Subject'})


def subject_edit_view(request, pk):
    """
    Edit subject details.
    """
    subj = get_object_or_404(Subject, pk=pk)
    _check_academic_management_perm(request.user, subj.department)

    if request.method == 'POST':
        form = SubjectForm(request.POST, instance=subj)
        if form.is_valid():
            dept = form.cleaned_data['department']
            _check_academic_management_perm(request.user, dept)

            form.save()
            log_audit(
                action='SUBJECT_UPDATED',
                request=request,
                target_model='Subject',
                target_record_id=str(subj.id),
                reason=f"Updated subject {subj.code}",
                metadata={'code': subj.code}
            )
            messages.success(request, f"Subject '{subj.code}' updated.")
            return redirect('academic:subject_list')
    else:
        form = SubjectForm(instance=subj)

    return render(request, 'academic/subject_form.html', {'form': form, 'subject': subj, 'title': f'Edit Subject: {subj.code}'})


def subject_toggle_active_view(request, pk):
    """
    Toggle subject active status.
    """
    subj = get_object_or_404(Subject, pk=pk)
    _check_academic_management_perm(request.user, subj.department)

    if request.method == 'POST':
        subj.is_active = not subj.is_active
        subj.save()
        log_audit(
            action='SUBJECT_TOGGLED',
            request=request,
            target_model='Subject',
            target_record_id=str(subj.id),
            reason=f"Toggled subject {subj.code} to {subj.is_active}",
            metadata={'code': subj.code, 'is_active': subj.is_active}
        )
        status_word = "activated" if subj.is_active else "deactivated"
        messages.success(request, f"Subject '{subj.code}' has been {status_word}.")

    return redirect('academic:subject_list')


# ==========================================
# 4. CLASS / SECTION MANAGEMENT
# ==========================================

def section_list_view(request):
    """
    Class sections list with enrolled student counts.
    """
    _check_academic_management_perm(request.user)

    sections = ClassSection.objects.select_related('department').annotate(
        student_count=Count('students', filter=Q(students__is_active=True)),
        assignment_count=Count('assignments', filter=Q(assignments__is_active=True))
    ).all()

    if is_hod_equivalent(request.user) and request.user.department:
        sections = sections.filter(department=request.user.department)

    return render(request, 'academic/section_list.html', {'sections': sections})


def section_detail_view(request, pk):
    """
    Detailed view of a section with list of enrolled students and subject assignments.
    """
    section = get_object_or_404(ClassSection.objects.select_related('department'), pk=pk)
    _check_academic_management_perm(request.user, section.department)

    students = section.students.filter(is_active=True).order_by('usn')
    assignments = section.assignments.select_related('lecturer', 'subject').filter(is_active=True)

    return render(request, 'academic/section_detail.html', {
        'section': section,
        'students': students,
        'assignments': assignments,
    })


def section_create_view(request):
    """
    Create a new class section.
    """
    _check_academic_management_perm(request.user)

    if request.method == 'POST':
        form = ClassSectionForm(request.POST)
        if form.is_valid():
            dept = form.cleaned_data['department']
            _check_academic_management_perm(request.user, dept)

            sec = form.save()
            log_audit(
                action='SECTION_CREATED',
                request=request,
                target_model='ClassSection',
                target_record_id=str(sec.id),
                reason=f"Created section {sec.display_name}",
                metadata={'section': sec.display_name}
            )
            messages.success(request, f"Class Section '{sec.display_name}' created successfully.")
            return redirect('academic:section_list')
    else:
        form = ClassSectionForm()

    return render(request, 'academic/section_form.html', {'form': form, 'title': 'Create Class Section'})


def section_edit_view(request, pk):
    """
    Edit class section details.
    """
    section = get_object_or_404(ClassSection, pk=pk)
    _check_academic_management_perm(request.user, section.department)

    if request.method == 'POST':
        form = ClassSectionForm(request.POST, instance=section)
        if form.is_valid():
            dept = form.cleaned_data['department']
            _check_academic_management_perm(request.user, dept)

            form.save()
            messages.success(request, f"Class Section '{section.display_name}' updated.")
            return redirect('academic:section_list')
    else:
        form = ClassSectionForm(instance=section)

    return render(request, 'academic/section_form.html', {'form': form, 'section': section, 'title': f'Edit Section: {section.display_name}'})


# ==========================================
# 5. SUBJECT ASSIGNMENT MANAGEMENT
# ==========================================

def assignment_list_view(request):
    """
    List of faculty-subject assignments.
    """
    _check_academic_management_perm(request.user)

    assignments = SubjectAssignment.objects.select_related(
        'lecturer', 'subject', 'class_section', 'class_section__department'
    ).all()

    if is_hod_equivalent(request.user) and request.user.department:
        assignments = assignments.filter(class_section__department=request.user.department)

    return render(request, 'academic/assignment_list.html', {'assignments': assignments})


def assignment_create_view(request):
    """
    Assign a faculty lecturer to teach a subject in a section.
    """
    _check_academic_management_perm(request.user)

    if request.method == 'POST':
        form = SubjectAssignmentForm(request.POST)
        if form.is_valid():
            sec = form.cleaned_data['class_section']
            _check_academic_management_perm(request.user, sec.department)

            assignment = form.save(commit=False)
            assignment.assigned_by = request.user
            assignment.save()

            log_audit(
                action='SUBJECT_ASSIGNED',
                request=request,
                target_model='SubjectAssignment',
                target_record_id=str(assignment.id),
                reason=f"Assigned {assignment.lecturer.full_name} to {assignment.subject.code} for {sec.display_name}",
                metadata={'lecturer': assignment.lecturer.faculty_id, 'subject': assignment.subject.code}
            )
            messages.success(request, f"Assigned '{assignment.lecturer.full_name}' to '{assignment.subject.code}' successfully.")
            return redirect('academic:assignment_list')
    else:
        form = SubjectAssignmentForm()

    return render(request, 'academic/assignment_form.html', {'form': form, 'title': 'Assign Lecturer to Subject'})


def assignment_toggle_active_view(request, pk):
    """
    Toggle assignment active status.
    """
    assignment = get_object_or_404(SubjectAssignment, pk=pk)
    _check_academic_management_perm(request.user, assignment.class_section.department)

    if request.method == 'POST':
        assignment.is_active = not assignment.is_active
        assignment.save()
        status_word = "activated" if assignment.is_active else "deactivated"
        messages.success(request, f"Assignment has been {status_word}.")

    return redirect('academic:assignment_list')


# ==========================================
# 6. BULK EXCEL IMPORT WORKFLOW
# ==========================================

def bulk_import_view(request):
    """
    Upload dashboard and historical import batches.
    """
    _check_academic_management_perm(request.user)

    form = BulkImportUploadForm(request.POST or None, request.FILES or None)
    batches = ImportBatch.objects.select_related('uploaded_by').all()[:15]

    return render(request, 'academic/bulk_import.html', {
        'form': form,
        'batches': batches,
    })


def bulk_import_template_download(request, template_type):
    """
    Download official .xlsx template for students, lecturers, subjects, or assignments.
    """
    _check_academic_management_perm(request.user)

    try:
        excel_stream = ExcelImportService.generate_template(template_type)
        response = HttpResponse(
            excel_stream.getvalue(),
            content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'
        )
        response['Content-Disposition'] = f'attachment; filename="AttendSync_{template_type.lower()}_template.xlsx"'
        return response
    except Exception as exc:
        messages.error(request, f"Could not generate template: {str(exc)}")
        return redirect('academic:bulk_import')


def bulk_import_preview_view(request):
    """
    Processes the uploaded spreadsheet, produces validation report and preview,
    and caches valid rows in session awaiting final confirmation.
    """
    _check_academic_management_perm(request.user)

    if request.method != 'POST':
        return redirect('academic:bulk_import')

    form = BulkImportUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        for field, errors in form.errors.items():
            for error in errors:
                messages.error(request, f"{error}")
        return redirect('academic:bulk_import')

    import_type = form.cleaned_data['import_type']
    uploaded_file = form.cleaned_data['file']

    user_dept = request.user.department if is_hod_equivalent(request.user) else None

    # Parse & validate
    result = ExcelImportService.parse_and_validate(uploaded_file, import_type, user_department=user_dept)

    if not result.get('success'):
        messages.error(request, result.get('error', 'Spreadsheet validation failed.'))
        return redirect('academic:bulk_import')

    # Cache preview data in user session for atomic commit
    request.session['pending_import'] = {
        'import_type': import_type,
        'file_name': uploaded_file.name,
        'valid_rows': result['valid_rows'],
    }

    return render(request, 'academic/import_preview.html', {
        'import_type': import_type,
        'file_name': uploaded_file.name,
        'total_rows': result['total_rows'],
        'valid_count': result['valid_count'],
        'error_count': result['error_count'],
        'valid_rows': result['valid_rows'],
        'error_rows': result['error_rows'],
    })


def bulk_import_commit_view(request):
    """
    Commits the validated rows from session into the database atomically.
    """
    _check_academic_management_perm(request.user)

    if request.method != 'POST':
        return redirect('academic:bulk_import')

    pending = request.session.get('pending_import')
    if not pending or not pending.get('valid_rows'):
        messages.error(request, "No verified import data found in session. Please upload again.")
        return redirect('academic:bulk_import')

    import_type = pending['import_type']
    valid_rows = pending['valid_rows']
    file_name = pending.get('file_name', 'import.xlsx')

    try:
        batch = ExcelImportService.commit_import(
            valid_rows=valid_rows,
            import_type=import_type,
            uploaded_by=request.user,
            file_name=file_name
        )

        log_audit(
            action='BULK_IMPORT_COMMITTED',
            request=request,
            target_model='ImportBatch',
            target_record_id=str(batch.id),
            reason=f"Committed {batch.successful_rows} records from {file_name}",
            metadata={'batch_id': batch.batch_id, 'import_type': import_type, 'count': batch.successful_rows}
        )

        # Clear session cache
        del request.session['pending_import']

        messages.success(
            request,
            f"Successfully imported {batch.successful_rows} {import_type.lower()} records (Batch: {batch.batch_id})!"
        )
    except Exception as exc:
        messages.error(request, f"Import transaction failed: {str(exc)}")

    return redirect('academic:bulk_import')
