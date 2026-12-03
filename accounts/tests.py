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


class AccountAuthorizationAndRoutingTests(TestCase):
    """Comprehensive tests for pending/approved/rejected/disabled accounts, 404 prevention, and 6-role routing."""

    def setUp(self):
        self.client = Client()
        self.dept_cse = Department.objects.create(code="CSE", name="Computer Science & Engineering")
        self.dept_ece = Department.objects.create(code="ECE", name="Electronics & Communication")

        self.admin = User.objects.create_user(
            username="auth_admin", password="Password@123", role=UserRole.ADMIN
        )
        self.hod_cse = User.objects.create_user(
            username="auth_hod", password="Password@123", role=UserRole.HOD,
            faculty_id="FAC-AUTH-01", department=self.dept_cse
        )
        self.ug_coord = User.objects.create_user(
            username="auth_ug", password="Password@123", role=UserRole.UG_COORDINATOR,
            faculty_id="FAC-AUTH-02", department=self.dept_cse
        )
        self.lecturer = User.objects.create_user(
            username="auth_lec", password="Password@123", role=UserRole.LECTURER,
            faculty_id="FAC-AUTH-03", department=self.dept_cse
        )
        self.coord = User.objects.create_user(
            username="auth_coord", password="Password@123", role=UserRole.EVENT_COORDINATOR,
            faculty_id="FAC-AUTH-04", department=self.dept_cse
        )

    def test_new_student_created_via_academic_defaults_to_pending_and_cannot_access_dashboard(self):
        """Creating a student profile without explicit authorization creates a PENDING portal account."""
        from academic.models import EnrollmentStatus, StudentProfile
        self.client.force_login(self.admin)
        resp = self.client.post(reverse('academic:student_create'), {
            'usn': '1CS24CS099',
            'full_name': 'Pending Student',
            'email': 'pending@college.edu',
            'phone': '9876543210',
            'department': self.dept_cse.id,
            'enrollment_status': EnrollmentStatus.ENROLLED,
            'is_active': True,
            'create_portal_user': True,
            # authorize_portal_user omitted -> defaults to False (PENDING)
        })
        self.assertEqual(resp.status_code, 302)
        profile = StudentProfile.objects.get(usn='1CS24CS099')
        self.assertEqual(profile.user.approval_status, 'PENDING')

        # Student attempts login -> blocked with awaiting authorization message
        self.client.logout()
        login_resp = self.client.post(reverse('accounts:login'), {
            'username': '1CS24CS099',
            'password': 'Pass@1CS2123',
        })
        self.assertEqual(login_resp.status_code, 200)
        self.assertContains(login_resp, 'awaiting authorization')
        self.assertFalse(login_resp.wsgi_request.user.is_authenticated)

        # Direct URL access attempt while force-logged-in -> middleware blocks, logs out, & redirects to account_status
        for protected_url in (
            reverse('core:student_dashboard'),
            reverse('attendance:student_dashboard'),
            reverse('academic:my_profile'),
            reverse('benefits:student_ticket_list'),
            reverse('notifications:list'),
        ):
            self.client.force_login(profile.user)
            r = self.client.get(protected_url)
            self.assertEqual(r.status_code, 302)
            self.assertIn(reverse('accounts:account_status'), r['Location'])

    def test_approve_student_then_login_and_access_dashboard(self):
        """Approving a pending student allows login and clean dashboard access without 404."""
        from academic.models import StudentProfile
        pending_user = User.objects.create_user(
            username='1CS24CS100', password='Password@123', role=UserRole.STUDENT,
            usn='1CS24CS100', department=self.dept_cse, approval_status='PENDING'
        )
        profile = StudentProfile.objects.create(
            user=pending_user, usn='1CS24CS100', full_name='Approved Student',
            department=self.dept_cse
        )

        # HOD of same department approves student
        self.client.force_login(self.hod_cse)
        approve_resp = self.client.post(reverse('academic:student_approve', args=[profile.id]))
        self.assertEqual(approve_resp.status_code, 302)
        pending_user.refresh_from_db()
        self.assertEqual(pending_user.approval_status, 'APPROVED')
        self.assertEqual(pending_user.approved_by, self.hod_cse)

        # Now student logs in and reaches student dashboard cleanly
        self.client.logout()
        login_resp = self.client.post(reverse('accounts:login'), {
            'username': '1CS24CS100',
            'password': 'Password@123',
        })
        self.assertRedirects(login_resp, reverse('core:student_dashboard'))
        dash_resp = self.client.get(reverse('core:student_dashboard'))
        self.assertEqual(dash_resp.status_code, 200)

    def test_rejected_and_disabled_students_are_blocked(self):
        """Rejected and disabled students cannot log in or access protected URLs."""
        rejected = User.objects.create_user(
            username='1CS24CS101', password='Password@123', role=UserRole.STUDENT,
            usn='1CS24CS101', department=self.dept_cse, approval_status='REJECTED',
            rejection_reason='Invalid USN proof'
        )
        disabled = User.objects.create_user(
            username='1CS24CS102', password='Password@123', role=UserRole.STUDENT,
            usn='1CS24CS102', department=self.dept_cse, is_active=False
        )

        r1 = self.client.post(reverse('accounts:login'), {'username': '1CS24CS101', 'password': 'Password@123'})
        self.assertEqual(r1.status_code, 200)
        self.assertContains(r1, 'rejected')
        self.assertFalse(r1.wsgi_request.user.is_authenticated)

        r2 = self.client.post(reverse('accounts:login'), {'username': '1CS24CS102', 'password': 'Password@123'})
        self.assertEqual(r2.status_code, 200)
        self.assertContains(r2, 'deactivated')
        self.assertFalse(r2.wsgi_request.user.is_authenticated)

        # Direct URL access blocked by middleware
        self.client.force_login(rejected)
        self.assertIn(reverse('accounts:account_status'), self.client.get(reverse('core:student_dashboard'))['Location'])

    def test_unlinked_approved_student_profile_does_not_404(self):
        """An approved student without a linked StudentProfile gets a friendly pending page instead of 404."""
        unlinked_student = User.objects.create_user(
            username='1CS24CS103', password='Password@123', role=UserRole.STUDENT,
            usn='1CS24CS103', department=self.dept_cse, approval_status='APPROVED'
        )
        self.client.force_login(unlinked_student)
        self.assertEqual(self.client.get(reverse('core:student_dashboard')).status_code, 200)
        self.assertEqual(self.client.get(reverse('academic:my_profile')).status_code, 200)
        att_resp = self.client.get(reverse('attendance:student_dashboard'), follow=True)
        self.assertEqual(att_resp.status_code, 200)

    def test_all_six_roles_dashboard_routing_and_logout(self):
        """Every valid authorized role routes to its designated dashboard and logs out cleanly."""
        approved_stu = User.objects.create_user(
            username='1CS24CS104', password='Password@123', role=UserRole.STUDENT,
            usn='1CS24CS104', department=self.dept_cse, approval_status='APPROVED'
        )
        role_targets = [
            (approved_stu, reverse('core:student_dashboard')),
            (self.lecturer, reverse('core:lecturer_dashboard')),
            (self.hod_cse, reverse('core:hod_dashboard')),
            (self.ug_coord, reverse('core:hod_dashboard')),
            (self.coord, reverse('core:coordinator_dashboard')),
            (self.admin, reverse('core:admin_dashboard')),
        ]
        for usr, expected_url in role_targets:
            self.client.force_login(usr)
            r = self.client.get(reverse('core:dashboard_router'))
            self.assertRedirects(r, expected_url)
            out = self.client.get(reverse('accounts:logout'))
            self.assertRedirects(out, reverse('accounts:login'))

    def test_student_cannot_approve_self_or_other_students(self):
        """Students cannot invoke approval endpoints."""
        from academic.models import StudentProfile
        stu_user = User.objects.create_user(
            username='1CS24CS105', password='Password@123', role=UserRole.STUDENT,
            usn='1CS24CS105', department=self.dept_cse, approval_status='APPROVED'
        )
        profile = StudentProfile.objects.create(
            user=stu_user, usn='1CS24CS105', full_name='Self Test', department=self.dept_cse
        )
        self.client.force_login(stu_user)
        self.assertEqual(self.client.post(reverse('accounts:user_approve', args=[stu_user.id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('academic:student_approve', args=[profile.id])).status_code, 403)
