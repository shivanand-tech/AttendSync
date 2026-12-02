import io
import re
import uuid
import openpyxl
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from django.db import transaction
from core.models import Department
from accounts.models import User, UserRole
from academic.models import (
    ClassSection, StudentProfile, LecturerProfile,
    Subject, SubjectAssignment, EnrollmentStatus, ImportBatch, ImportType
)


def _sanitize_cell_value(val):
    """
    Strip and sanitize cell values.
    Disallows spreadsheet formula injection (=, +, -, @).
    """
    if val is None:
        return ""
    text = str(val).strip()
    if text.startswith(('=', '+', '-', '@')):
        text = text[1:].strip()
    return text


class ExcelImportService:
    """
    Service for parsing, validating, previewing, and committing bulk Excel datasets.
    """

    @staticmethod
    def generate_template(import_type):
        """
        Builds a styled, downloadable .xlsx template with column guidance.
        """
        wb = openpyxl.Workbook()
        ws = wb.active

        header_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        header_fill = PatternFill(start_color="1E3A8A", end_color="1E3A8A", fill_type="solid")
        thin_border = Border(
            left=Side(style='thin', color="E2E8F0"),
            right=Side(style='thin', color="E2E8F0"),
            top=Side(style='thin', color="E2E8F0"),
            bottom=Side(style='thin', color="E2E8F0")
        )

        if import_type == ImportType.STUDENTS:
            ws.title = "Students_Import"
            headers = ["USN", "Full Name", "Email", "Phone", "Department Code", "Semester", "Section", "Academic Year"]
            samples = [
                ["1CS21CS050", "Praveen Rao", "praveen.rao@college.edu", "9876543210", "CSE", 5, "A", "2025-2026"],
                ["1CS21CS051", "Kavya Murthy", "kavya.m@college.edu", "9876543211", "CSE", 5, "A", "2025-2026"]
            ]
        elif import_type == ImportType.LECTURERS:
            ws.title = "Lecturers_Import"
            headers = ["Faculty ID", "Full Name", "Email", "Phone", "Department Code", "Designation"]
            samples = [
                ["FAC-CSE-105", "Dr. Ramesh Babu", "ramesh.babu@college.edu", "9845099887", "CSE", "Associate Professor"],
                ["FAC-CSE-106", "Prof. Sunita Rao", "sunita.rao@college.edu", "9845099888", "CSE", "Assistant Professor"]
            ]
        elif import_type == ImportType.SUBJECTS:
            ws.title = "Subjects_Import"
            headers = ["Subject Code", "Subject Name", "Credits", "Semester", "Department Code"]
            samples = [
                ["CS505", "Principles of Artificial Intelligence", 4, 5, "CSE"],
                ["CS506", "Advanced Algorithm Design", 3, 5, "CSE"]
            ]
        elif import_type == ImportType.ASSIGNMENTS:
            ws.title = "Assignments_Import"
            headers = ["Faculty ID", "Subject Code", "Department Code", "Semester", "Section", "Academic Year"]
            samples = [
                ["FAC-CSE-101", "CS501", "CSE", 5, "A", "2025-2026"],
                ["FAC-HOD-01", "CS502", "CSE", 5, "A", "2025-2026"]
            ]
        else:
            raise ValueError(f"Unsupported template type: {import_type}")

        # Write Headers
        ws.append(headers)
        for col_idx in range(1, len(headers) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = Alignment(horizontal="center", vertical="center")
            ws.column_dimensions[openpyxl.utils.get_column_letter(col_idx)].width = 22

        # Write Samples
        for row in samples:
            ws.append(row)

        output = io.BytesIO()
        wb.save(output)
        output.seek(0)
        return output

    @staticmethod
    def parse_and_validate(uploaded_file, import_type, user_department=None):
        """
        Parses uploaded spreadsheet, executes validation, detects duplicates,
        and produces preview dataset with detailed error reasons.
        """
        try:
            wb = openpyxl.load_workbook(uploaded_file, data_only=True)
            ws = wb.active
        except Exception as exc:
            return {
                'success': False,
                'error': f"Could not read spreadsheet file: {str(exc)}",
            }

        rows = list(ws.iter_rows(values_only=True))
        if len(rows) < 2:
            return {
                'success': False,
                'error': "Spreadsheet is empty or missing data rows.",
            }

        headers = [_sanitize_cell_value(h).lower() for h in rows[0]]
        data_rows = rows[1:]

        valid_rows = []
        error_rows = []
        seen_keys = set()

        # Cache existing departments for quick lookup
        dept_cache = {d.code.upper(): d for d in Department.objects.all()}

        for row_num, raw_row in enumerate(data_rows, start=2):
            # Skip empty rows
            if not any(raw_row):
                continue

            row_data = [_sanitize_cell_value(val) for val in raw_row]
            errors = []

            if import_type == ImportType.STUDENTS:
                # Expected: USN, Full Name, Email, Phone, Dept, Semester, Section, Academic Year
                if len(row_data) < 5:
                    error_rows.append({'row': row_num, 'record_display': str(row_data), 'errors': ['Insufficient columns in row.']})
                    continue

                usn = row_data[0].upper()
                name = row_data[1]
                email = row_data[2] if len(row_data) > 2 else ""
                phone = row_data[3] if len(row_data) > 3 else ""
                dept_code = row_data[4].upper() if len(row_data) > 4 else ""
                sem_str = row_data[5] if len(row_data) > 5 else "1"
                section = row_data[6].upper() if len(row_data) > 6 else "A"
                ay = row_data[7] if len(row_data) > 7 else "2025-2026"

                if not usn:
                    errors.append("USN is required.")
                elif not re.match(r'^[A-Z0-9]{5,20}$', usn):
                    errors.append(f"USN '{usn}' has invalid format.")
                elif usn in seen_keys:
                    errors.append(f"Duplicate USN '{usn}' in this spreadsheet.")
                elif StudentProfile.objects.filter(usn=usn).exists():
                    errors.append(f"USN '{usn}' already exists in database.")

                seen_keys.add(usn)

                if not name:
                    errors.append("Full Name is required.")

                dept = dept_cache.get(dept_code)
                if not dept:
                    errors.append(f"Department code '{dept_code}' does not exist.")
                elif user_department and dept.id != user_department.id:
                    errors.append(f"Unauthorized: You can only import into department {user_department.code}.")

                try:
                    sem = int(sem_str)
                    if sem < 1 or sem > 8:
                        errors.append("Semester must be between 1 and 8.")
                except ValueError:
                    errors.append(f"Invalid semester '{sem_str}'.")

                record = {
                    'row': row_num,
                    'primary_id': usn,
                    'name_display': name,
                    'scope_display': f"Sem {sem_str} Sec {section} ({ay})",
                    'usn': usn,
                    'full_name': name,
                    'email': email,
                    'phone': phone,
                    'department_code': dept_code,
                    'semester': sem_str,
                    'section': section,
                    'academic_year': ay,
                }

            elif import_type == ImportType.LECTURERS:
                # Expected: Faculty ID, Name, Email, Phone, Dept, Designation
                if len(row_data) < 4:
                    error_rows.append({'row': row_num, 'record_display': str(row_data), 'errors': ['Insufficient columns.']})
                    continue

                fid = row_data[0].upper()
                name = row_data[1]
                email = row_data[2] if len(row_data) > 2 else ""
                phone = row_data[3] if len(row_data) > 3 else ""
                dept_code = row_data[4].upper() if len(row_data) > 4 else ""
                desig = row_data[5] if len(row_data) > 5 else "Assistant Professor"

                if not fid:
                    errors.append("Faculty ID is required.")
                elif fid in seen_keys:
                    errors.append(f"Duplicate Faculty ID '{fid}' in sheet.")
                elif LecturerProfile.objects.filter(faculty_id=fid).exists():
                    errors.append(f"Faculty ID '{fid}' already exists in database.")
                seen_keys.add(fid)

                if not name:
                    errors.append("Name is required.")

                dept = dept_cache.get(dept_code)
                if not dept:
                    errors.append(f"Department code '{dept_code}' does not exist.")
                elif user_department and dept.id != user_department.id:
                    errors.append(f"Unauthorized department {dept_code}.")

                record = {
                    'row': row_num,
                    'primary_id': fid,
                    'name_display': name,
                    'scope_display': desig,
                    'faculty_id': fid,
                    'full_name': name,
                    'email': email,
                    'phone': phone,
                    'department_code': dept_code,
                    'designation': desig,
                }

            elif import_type == ImportType.SUBJECTS:
                # Expected: Code, Name, Credits, Semester, Dept
                if len(row_data) < 4:
                    error_rows.append({'row': row_num, 'record_display': str(row_data), 'errors': ['Insufficient columns.']})
                    continue

                code = row_data[0].upper()
                name = row_data[1]
                credits_str = row_data[2] if len(row_data) > 2 else "4"
                sem_str = row_data[3] if len(row_data) > 3 else "1"
                dept_code = row_data[4].upper() if len(row_data) > 4 else ""

                if not code:
                    errors.append("Subject Code is required.")
                if not name:
                    errors.append("Subject Name is required.")

                dept = dept_cache.get(dept_code)
                if not dept:
                    errors.append(f"Department '{dept_code}' does not exist.")
                elif user_department and dept.id != user_department.id:
                    errors.append(f"Unauthorized department {dept_code}.")
                elif code:
                    combo_key = f"{code}_{dept_code}"
                    if combo_key in seen_keys:
                        errors.append(f"Duplicate subject '{code}' in sheet for {dept_code}.")
                    elif Subject.objects.filter(code=code, department=dept).exists():
                        errors.append(f"Subject '{code}' already exists in {dept_code}.")
                    seen_keys.add(combo_key)

                try:
                    c = int(credits_str)
                    if c < 1 or c > 12:
                        errors.append("Credits must be 1 to 12.")
                except ValueError:
                    errors.append("Invalid credits.")

                try:
                    s = int(sem_str)
                    if s < 1 or s > 8:
                        errors.append("Semester must be 1 to 8.")
                except ValueError:
                    errors.append("Invalid semester.")

                record = {
                    'row': row_num,
                    'primary_id': code,
                    'name_display': name,
                    'scope_display': f"Sem {sem_str} ({credits_str} Credits)",
                    'code': code,
                    'name': name,
                    'credits': credits_str,
                    'semester': sem_str,
                    'department_code': dept_code,
                }

            elif import_type == ImportType.ASSIGNMENTS:
                # Expected: Faculty ID, Subject Code, Dept, Semester, Section, Academic Year
                if len(row_data) < 5:
                    error_rows.append({'row': row_num, 'record_display': str(row_data), 'errors': ['Insufficient columns.']})
                    continue

                fid = row_data[0].upper()
                code = row_data[1].upper()
                dept_code = row_data[2].upper() if len(row_data) > 2 else ""
                sem_str = row_data[3] if len(row_data) > 3 else "1"
                sec = row_data[4].upper() if len(row_data) > 4 else "A"
                ay = row_data[5] if len(row_data) > 5 else "2025-2026"

                dept = dept_cache.get(dept_code)
                if not dept:
                    errors.append(f"Department '{dept_code}' not found.")
                elif user_department and dept.id != user_department.id:
                    errors.append(f"Unauthorized department {dept_code}.")

                lec = LecturerProfile.objects.filter(faculty_id=fid).first()
                if not lec:
                    errors.append(f"Faculty ID '{fid}' not found.")

                subj = Subject.objects.filter(code=code, department=dept).first() if dept else None
                if not subj:
                    errors.append(f"Subject '{code}' not found in {dept_code}.")

                combo_key = f"{code}_{dept_code}_{sem_str}_{sec}_{ay}"
                if combo_key in seen_keys:
                    errors.append("Duplicate assignment in sheet.")
                seen_keys.add(combo_key)

                record = {
                    'row': row_num,
                    'primary_id': f"{fid} -> {code}",
                    'name_display': f"Course {code}",
                    'scope_display': f"Sem {sem_str} Sec {sec} ({ay})",
                    'faculty_id': fid,
                    'subject_code': code,
                    'department_code': dept_code,
                    'semester': sem_str,
                    'section': sec,
                    'academic_year': ay,
                }
            else:
                errors.append(f"Unsupported import type {import_type}")
                record = {'row': row_num, 'data': row_data}

            if errors:
                display = str(record.get('usn') or record.get('faculty_id') or record.get('code') or record.get('subject_code') or row_data)
                error_rows.append({'row': row_num, 'record_display': display, 'errors': errors})
            else:
                valid_rows.append(record)

        return {
            'success': True,
            'import_type': import_type,
            'total_rows': len(valid_rows) + len(error_rows),
            'valid_count': len(valid_rows),
            'error_count': len(error_rows),
            'valid_rows': valid_rows,
            'error_rows': error_rows,
        }

    @staticmethod
    @transaction.atomic
    def commit_import(valid_rows, import_type, uploaded_by, file_name="import.xlsx"):
        """
        Executes atomic database insertion of verified rows and logs batch audit.
        """
        batch_id = f"BATCH-{uuid.uuid4().hex[:8].upper()}"
        created_count = 0
        dept_cache = {d.code.upper(): d for d in Department.objects.all()}

        if import_type == ImportType.STUDENTS:
            for row in valid_rows:
                dept = dept_cache.get(row['department_code'].upper())
                sem = int(row['semester'])
                sec = row['section'].upper()
                ay = row['academic_year']

                # Create or locate class section
                class_sec, _ = ClassSection.objects.get_or_create(
                    department=dept,
                    semester=sem,
                    section=sec,
                    academic_year=ay,
                    defaults={'is_active': True}
                )

                # Provision user account
                usn = row['usn'].upper()
                user, _ = User.objects.get_or_create(
                    username=usn,
                    defaults={
                        'full_name': row['full_name'],
                        'email': row.get('email', ''),
                        'role': UserRole.STUDENT,
                        'department': dept,
                        'usn': usn,
                        'is_active': True,
                    }
                )
                user.set_password(f"Pass@{usn[:4]}123")
                user.save()

                # Student Profile
                StudentProfile.objects.create(
                    user=user,
                    usn=usn,
                    full_name=row['full_name'],
                    email=row.get('email', ''),
                    phone=row.get('phone', ''),
                    department=dept,
                    class_section=class_sec,
                    semester=sem,
                    section=sec,
                    academic_year=ay,
                    enrollment_status=EnrollmentStatus.ENROLLED,
                    is_active=True,
                )
                created_count += 1

        elif import_type == ImportType.LECTURERS:
            for row in valid_rows:
                dept = dept_cache.get(row['department_code'].upper())
                fid = row['faculty_id'].upper()

                user, _ = User.objects.get_or_create(
                    username=fid,
                    defaults={
                        'full_name': row['full_name'],
                        'email': row.get('email', ''),
                        'role': UserRole.LECTURER,
                        'department': dept,
                        'faculty_id': fid,
                        'is_active': True,
                    }
                )
                user.set_password(f"Pass@{fid[:4]}123")
                user.save()

                LecturerProfile.objects.create(
                    user=user,
                    faculty_id=fid,
                    full_name=row['full_name'],
                    email=row.get('email', ''),
                    phone=row.get('phone', ''),
                    department=dept,
                    designation=row.get('designation', 'Assistant Professor'),
                    is_active=True,
                )
                created_count += 1

        elif import_type == ImportType.SUBJECTS:
            for row in valid_rows:
                dept = dept_cache.get(row['department_code'].upper())
                Subject.objects.create(
                    code=row['code'].upper(),
                    name=row['name'],
                    credits=int(row['credits']),
                    semester=int(row['semester']),
                    department=dept,
                    is_active=True,
                )
                created_count += 1

        elif import_type == ImportType.ASSIGNMENTS:
            for row in valid_rows:
                dept = dept_cache.get(row['department_code'].upper())
                lec = LecturerProfile.objects.get(faculty_id=row['faculty_id'].upper())
                subj = Subject.objects.get(code=row['subject_code'].upper(), department=dept)
                class_sec, _ = ClassSection.objects.get_or_create(
                    department=dept,
                    semester=int(row['semester']),
                    section=row['section'].upper(),
                    academic_year=row['academic_year'],
                    defaults={'is_active': True}
                )
                SubjectAssignment.objects.create(
                    lecturer=lec,
                    subject=subj,
                    class_section=class_sec,
                    academic_year=row['academic_year'],
                    assigned_by=uploaded_by,
                    is_active=True,
                )
                created_count += 1

        batch = ImportBatch.objects.create(
            batch_id=batch_id,
            import_type=import_type,
            uploaded_by=uploaded_by,
            file_name=file_name,
            total_rows=len(valid_rows),
            successful_rows=created_count,
            failed_rows=0,
            summary={'imported_items': created_count}
        )

        return batch
