import io
import openpyxl
from django.test import TestCase, Client
from django.urls import reverse
from core.models import Department
from accounts.models import User, UserRole
from academic.models import (
    ClassSection, StudentProfile, LecturerProfile,
    Subject, SubjectAssignment, EnrollmentStatus, ImportType, ImportBatch
)
from academic.services.excel_importer import ExcelImportService


class AcademicDataTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.dept_cse = Department.objects.create(name="Computer Science", code="CSE")
        self.dept_ece = Department.objects.create(name="Electronics", code="ECE")

        # Admin user
        self.admin = User.objects.create_user(
            username="admin_test",
            password="AdminPass@123",
            role=UserRole.ADMIN,
            is_staff=True,
            is_superuser=True
        )

        # HOD CSE user
        self.hod_cse = User.objects.create_user(
            username="hod_cse_test",
            password="HodPass@123",
            role=UserRole.HOD,
            department=self.dept_cse,
            faculty_id="FAC-HOD-CSE"
        )

        # Lecturer user
        self.lecturer_user = User.objects.create_user(
            username="lec_cse_test",
            password="LecPass@123",
            role=UserRole.LECTURER,
            department=self.dept_cse,
            faculty_id="FAC-LEC-01"
        )
        self.lecturer_prof = LecturerProfile.objects.create(
            user=self.lecturer_user,
            faculty_id="FAC-LEC-01",
            full_name="Prof. Test Lecturer",
            department=self.dept_cse
        )

        # Student user
        self.student_user = User.objects.create_user(
            username="1CS21CS088",
            password="StudentPass@123",
            role=UserRole.STUDENT,
            department=self.dept_cse,
            usn="1CS21CS088"
        )

        # Class section
        self.section = ClassSection.objects.create(
            department=self.dept_cse,
            semester=5,
            section="A",
            academic_year="2025-2026"
        )

        # Student Profile
        self.student_prof = StudentProfile.objects.create(
            user=self.student_user,
            usn="1CS21CS088",
            full_name="Ananya Rao",
            department=self.dept_cse,
            class_section=self.section,
            semester=5,
            section="A"
        )

        # Subject
        self.subject = Subject.objects.create(
            code="CS501",
            name="Database Systems",
            credits=4,
            semester=5,
            department=self.dept_cse
        )

    def test_student_profile_creation_and_usn_uniqueness(self):
        """Validates student creation and enforces unique USN."""
        self.client.login(username="admin_test", password="AdminPass@123")
        post_data = {
            'usn': '1CS21CS089',
            'full_name': 'Bhavin Patel',
            'email': 'bhavin@college.edu',
            'department': self.dept_cse.id,
            'class_section': self.section.id,
            'enrollment_status': EnrollmentStatus.ENROLLED,
            'is_active': True,
            'create_portal_user': True,
        }
        response = self.client.post(reverse('academic:student_create'), post_data)
        self.assertEqual(response.status_code, 302)
        new_stu = StudentProfile.objects.get(usn='1CS21CS089')
        self.assertEqual(new_stu.full_name, 'Bhavin Patel')
        self.assertIsNotNone(new_stu.user)  # Verify portal account was provisioned

        # Attempt duplicate USN
        resp_dup = self.client.post(reverse('academic:student_create'), post_data)
        self.assertEqual(resp_dup.status_code, 200)
        self.assertFormError(resp_dup.context['form'], 'usn', 'A student profile with this USN already exists.')

    def test_student_self_view_permission(self):
        """Student can view their own profile but cannot access management directory."""
        self.client.login(username="1CS21CS088", password="StudentPass@123")
        # Self-view allowed
        res_self = self.client.get(reverse('academic:my_profile'))
        self.assertEqual(res_self.status_code, 200)
        self.assertContains(res_self, "1CS21CS088")

        # Student cannot access student directory (403)
        res_dir = self.client.get(reverse('academic:student_list'))
        self.assertEqual(res_dir.status_code, 403)

    def test_lecturer_assignment_view_and_isolation(self):
        """Lecturer can view their teaching assignments but cannot access admin academic CRUD."""
        self.client.login(username="lec_cse_test", password="LecPass@123")
        res_my = self.client.get(reverse('academic:my_assignments'))
        self.assertEqual(res_my.status_code, 200)

        # Lecturer cannot create subjects (403)
        res_sub = self.client.get(reverse('academic:subject_create'))
        self.assertEqual(res_sub.status_code, 403)

    def test_hod_department_boundary_enforcement(self):
        """HOD can view and manage their department, but is blocked from other departments."""
        self.client.login(username="hod_cse_test", password="HodPass@123")

        # HOD CSE can access student list (scoped to CSE)
        res_list = self.client.get(reverse('academic:student_list'))
        self.assertEqual(res_list.status_code, 200)

        # HOD CSE trying to create a student in ECE must be blocked with 403
        post_ece_student = {
            'usn': '1EC21EC001',
            'full_name': 'ECE Student',
            'department': self.dept_ece.id,
            'enrollment_status': EnrollmentStatus.ENROLLED,
            'is_active': True,
        }
        res_block = self.client.post(reverse('academic:student_create'), post_ece_student)
        self.assertEqual(res_block.status_code, 403)

    def test_subject_semester_assignment_validation(self):
        """Subject semester must match the class section semester."""
        # Create a semester 7 subject
        subj_sem7 = Subject.objects.create(
            code="CS701",
            name="Cloud Architecture",
            credits=4,
            semester=7,
            department=self.dept_cse
        )
        self.client.login(username="admin_test", password="AdminPass@123")
        # Try to assign semester 7 subject to semester 5 section
        resp = self.client.post(reverse('academic:assignment_create'), {
            'lecturer': self.lecturer_prof.id,
            'subject': subj_sem7.id,
            'class_section': self.section.id,  # semester 5
            'academic_year': '2025-2026',
            'is_active': True,
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFormError(resp.context['form'], 'subject', 'Subject semester (7) does not match section semester (5).')

    def test_bulk_excel_import_workflow(self):
        """Test template download, excel parse/validation, and atomic commit."""
        self.client.login(username="admin_test", password="AdminPass@123")

        # 1. Download template
        res_tpl = self.client.get(reverse('academic:bulk_import_template', args=['STUDENTS']))
        self.assertEqual(res_tpl.status_code, 200)
        self.assertIn('application/vnd.openxmlformats', res_tpl['Content-Type'])

        # 2. Build mock Excel workbook
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(["USN", "Full Name", "Email", "Phone", "Department Code", "Semester", "Section", "Academic Year"])
        ws.append(["1CS21CS091", "Excel Student One", "s1@college.edu", "9876543291", "CSE", 5, "A", "2025-2026"])
        ws.append(["1CS21CS092", "Excel Student Two", "s2@college.edu", "9876543292", "CSE", 5, "A", "2025-2026"])
        # Add duplicate row to test duplicate detection
        ws.append(["1CS21CS091", "Duplicate Row", "dup@college.edu", "9876543291", "CSE", 5, "A", "2025-2026"])

        excel_buf = io.BytesIO()
        wb.save(excel_buf)
        excel_buf.seek(0)
        excel_buf.name = "test_import.xlsx"

        # 3. Upload & Preview
        res_prev = self.client.post(reverse('academic:bulk_import_preview'), {
            'import_type': ImportType.STUDENTS,
            'file': excel_buf,
        })
        self.assertEqual(res_prev.status_code, 200)
        self.assertEqual(res_prev.context['valid_count'], 2)
        self.assertEqual(res_prev.context['error_count'], 1)  # Duplicate rejected

        # 4. Commit verified records
        res_commit = self.client.post(reverse('academic:bulk_import_commit'))
        self.assertEqual(res_commit.status_code, 302)

        # Verify records exist in database
        self.assertTrue(StudentProfile.objects.filter(usn='1CS21CS091').exists())
        self.assertTrue(StudentProfile.objects.filter(usn='1CS21CS092').exists())
        self.assertEqual(ImportBatch.objects.count(), 1)
