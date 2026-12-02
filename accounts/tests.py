from django.test import TestCase, Client
from django.urls import reverse
from accounts.models import User, UserRole
from core.models import Department, AuditLog
from accounts.rate_limit import clear_failed_attempts, is_rate_limited


class AuthenticationAndRBACྲTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.dept = Department.objects.create(name="Computer Science", code="CSE")

        # Create test users for each role
        self.admin = User.objects.create_user(
            username="test_admin",
            password="SecurePass@123",
            role=UserRole.ADMIN,
            is_staff=True,
            is_superuser=True,
            department=self.dept
        )
        self.hod = User.objects.create_user(
            username="test_hod",
            password="SecurePass@123",
            role=UserRole.HOD,
            faculty_id="FAC-HOD-99",
            department=self.dept
        )
        self.lecturer = User.objects.create_user(
            username="test_lecturer",
            password="SecurePass@123",
            role=UserRole.LECTURER,
            faculty_id="FAC-LEC-99",
            department=self.dept
        )
        self.coordinator = User.objects.create_user(
            username="test_coord",
            password="SecurePass@123",
            role=UserRole.EVENT_COORDINATOR,
            faculty_id="FAC-CRD-99",
            department=self.dept
        )
        self.student = User.objects.create_user(
            username="1CS21CS099",
            password="SecurePass@123",
            role=UserRole.STUDENT,
            usn="1CS21CS099",
            department=self.dept
        )
        self.inactive_user = User.objects.create_user(
            username="inactive_student",
            password="SecurePass@123",
            role=UserRole.STUDENT,
            usn="1CS21CS998",
            is_active=False,
            department=self.dept
        )

    def test_login_success_and_role_redirect_student(self):
        """Test student login redirects to student dashboard."""
        response = self.client.post(reverse('accounts:login'), {
            'username': '1CS21CS099',
            'password': 'SecurePass@123',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'dashboards/student.html')
        self.assertTrue(response.context['user'].is_authenticated)

    def test_login_success_and_role_redirect_lecturer(self):
        """Test lecturer login redirects to lecturer dashboard."""
        response = self.client.post(reverse('accounts:login'), {
            'username': 'test_lecturer',
            'password': 'SecurePass@123',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'dashboards/lecturer.html')

    def test_login_success_and_role_redirect_hod(self):
        """Test HOD login redirects to HOD dashboard."""
        response = self.client.post(reverse('accounts:login'), {
            'username': 'test_hod',
            'password': 'SecurePass@123',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'dashboards/hod.html')

    def test_login_success_and_role_redirect_admin(self):
        """Test Admin login redirects to Admin dashboard."""
        response = self.client.post(reverse('accounts:login'), {
            'username': 'test_admin',
            'password': 'SecurePass@123',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'dashboards/admin.html')

    def test_invalid_login_fails_without_revealing_user_existence(self):
        """Invalid credentials must return generic error and not authenticate."""
        response = self.client.post(reverse('accounts:login'), {
            'username': 'non_existent_user',
            'password': 'WrongPassword123',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Invalid credentials")

    def test_inactive_user_cannot_login(self):
        """Inactive accounts must be blocked from logging in."""
        response = self.client.post(reverse('accounts:login'), {
            'username': 'inactive_student',
            'password': 'SecurePass@123',
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Your account has been deactivated")

    def test_logout_works(self):
        """Test logout terminates session and redirects to login."""
        self.client.login(username='test_admin', password='SecurePass@123')
        response = self.client.get(reverse('accounts:logout'), follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'auth/login.html')
        self.assertFalse(response.context['user'].is_authenticated)

    def test_student_cannot_access_lecturer_dashboard(self):
        """Student must be denied access to lecturer dashboard (403)."""
        self.client.login(username='1CS21CS099', password='SecurePass@123')
        response = self.client.get(reverse('core:lecturer_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_student_cannot_access_hod_dashboard(self):
        """Student must be denied access to HOD dashboard (403)."""
        self.client.login(username='1CS21CS099', password='SecurePass@123')
        response = self.client.get(reverse('core:hod_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_student_cannot_access_admin_dashboard(self):
        """Student must be denied access to admin dashboard (403)."""
        self.client.login(username='1CS21CS099', password='SecurePass@123')
        response = self.client.get(reverse('core:admin_dashboard'))
        self.assertEqual(response.status_code, 403)

    def test_lecturer_cannot_access_hod_or_admin_dashboard(self):
        """Lecturer must receive 403 on HOD or Admin pages."""
        self.client.login(username='test_lecturer', password='SecurePass@123')
        self.assertEqual(self.client.get(reverse('core:hod_dashboard')).status_code, 403)
        self.assertEqual(self.client.get(reverse('core:admin_dashboard')).status_code, 403)

    def test_coordinator_cannot_access_admin_or_hod_pages(self):
        """Coordinator must receive 403 on HOD or Admin routes."""
        self.client.login(username='test_coord', password='SecurePass@123')
        self.assertEqual(self.client.get(reverse('core:hod_dashboard')).status_code, 403)
        self.assertEqual(self.client.get(reverse('core:admin_dashboard')).status_code, 403)

    def test_hod_cannot_access_admin_dashboard(self):
        """HOD must receive 403 on admin console."""
        self.client.login(username='test_hod', password='SecurePass@123')
        self.assertEqual(self.client.get(reverse('core:admin_dashboard')).status_code, 403)

    def test_unauthenticated_redirects_to_login(self):
        """Unauthenticated user accessing protected route must be redirected to login with next param."""
        response = self.client.get(reverse('core:student_dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('accounts:login'), response.url)


class AdminUserManagementTests(TestCase):
    def setUp(self):
        self.client = Client()
        self.dept = Department.objects.create(name="Mechanical Eng", code="MECH")
        self.admin = User.objects.create_user(
            username="admin_manager",
            password="AdminPass@123",
            role=UserRole.ADMIN,
            is_staff=True,
            is_superuser=True
        )
        self.client.login(username="admin_manager", password="AdminPass@123")

    def test_admin_can_create_student_user(self):
        """Admin can successfully provision a student account."""
        post_data = {
            'username': '1ME22CS010',
            'full_name': 'Test Student',
            'email': 'student@mech.edu',
            'role': UserRole.STUDENT,
            'department': self.dept.id,
            'usn': '1ME22CS010',
            'password': 'ComplexPass@2026',
            'confirm_password': 'ComplexPass@2026',
            'is_active': True,
        }
        response = self.client.post(reverse('accounts:user_create'), post_data)
        self.assertEqual(response.status_code, 302)
        new_student = User.objects.get(username='1ME22CS010')
        self.assertEqual(new_student.usn, '1ME22CS010')
        self.assertEqual(new_student.role, UserRole.STUDENT)
        self.assertTrue(new_student.check_password('ComplexPass@2026'))

    def test_student_usn_is_mandatory(self):
        """Creating student without USN should raise form validation error."""
        post_data = {
            'username': 'student_no_usn',
            'full_name': 'No USN',
            'role': UserRole.STUDENT,
            'department': self.dept.id,
            'usn': '',
            'password': 'ComplexPass@2026',
            'confirm_password': 'ComplexPass@2026',
            'is_active': True,
        }
        response = self.client.post(reverse('accounts:user_create'), post_data)
        self.assertEqual(response.status_code, 200)
        self.assertFormError(response.context['form'], 'usn', 'USN is mandatory for Student accounts.')

    def test_admin_cannot_deactivate_self(self):
        """Admin is prevented from deactivating their own account."""
        response = self.client.post(reverse('accounts:user_toggle_active', args=[self.admin.id]))
        self.assertEqual(response.status_code, 302)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)

    def test_admin_reset_password(self):
        """Admin can securely reset another user's password."""
        target = User.objects.create_user(
            username="target_user",
            password="OldPassword123",
            role=UserRole.STUDENT,
            usn="1ME22CS999"
        )
        response = self.client.post(reverse('accounts:user_reset_password', args=[target.id]), {
            'new_password': 'NewPassword@2026',
            'confirm_password': 'NewPassword@2026',
        })
        self.assertEqual(response.status_code, 302)
        target.refresh_from_db()
        self.assertTrue(target.check_password('NewPassword@2026'))

    def test_audit_log_created_on_actions(self):
        """Verify audit logs are created for user creation."""
        initial_count = AuditLog.objects.count()
        self.client.post(reverse('accounts:user_create'), {
            'username': 'audit_test_user',
            'full_name': 'Audit User',
            'role': UserRole.STUDENT,
            'department': self.dept.id,
            'usn': '1ME22CS888',
            'password': 'ComplexPass@2026',
            'confirm_password': 'ComplexPass@2026',
            'is_active': True,
        })
        self.assertGreater(AuditLog.objects.count(), initial_count)
        latest = AuditLog.objects.first()
        self.assertEqual(latest.action, 'USER_CREATED')
