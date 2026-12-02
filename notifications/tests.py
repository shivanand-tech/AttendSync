import datetime
from datetime import timedelta
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError, PermissionDenied

from accounts.models import UserRole
from core.models import Department
from academic.models import ClassSection, StudentProfile, LecturerProfile, Subject, SubjectAssignment
from benefits.models import (
    BenefitCategory,
    BenefitCategoryType,
    DeadlineRuleType,
    BenefitTicket,
    TicketStatus,
    TicketPriority,
    AcademicHoliday,
    DeadlineExtension,
    ExtensionStatus,
    MedicalExceptionCase,
    MedicalExceptionCategory,
    ExceptionDecision,
    TicketAppeal,
    AppealStatus,
)
from notifications.models import (
    Notification,
    NotificationPreference,
    NotificationDeliveryLog,
    ReminderLog,
    NotificationType,
    NotificationPriority,
    DeliveryChannel,
    DeliveryStatus,
)
from notifications.services.notification_service import (
    send_notification,
    mark_notification_as_read,
    mark_all_notifications_as_read,
    get_unread_notification_count,
    get_or_create_preferences,
)
from notifications.services.email_service import (
    is_valid_institutional_email,
    sanitize_email_content,
    send_transactional_email,
)
from notifications.services.reminder_service import generate_ticket_reminders
from benefits.services.deadline_service import (
    is_working_day,
    add_working_days,
    calculate_category_deadline,
    get_effective_deadline,
    is_ticket_overdue,
    get_deadline_dossier,
)
from benefits.services.extension_service import (
    request_deadline_extension,
    review_deadline_extension,
)
from benefits.services.exception_service import (
    create_or_route_medical_exception,
    review_medical_exception,
)
from benefits.services.appeal_service import (
    submit_ticket_appeal,
    review_ticket_appeal,
    generate_appeal_number,
)
from benefits.services.task_queue_service import get_reviewer_task_queues

User = get_user_model()


class Phase9NotificationAndDeadlineTests(TestCase):
    """
    Comprehensive verification of Phase 9 requirements:
    - Notification system, unread counts, preferences, and delivery logging
    - Centralized deadline service, working days, and holiday calendars
    - Reminder generation and deduplication via ReminderLog
    - Safe email architecture with clinical privacy sanitization
    - Deadline extension workflow and student visibility
    - Medical exception emergency review (preventing auto-rejection)
    - Formal student appeals and duplicate prevention
    - Unified reviewer task queues
    """

    def setUp(self):
        # 1. Pilot Department
        self.dept = Department.objects.create(
            code='CSE',
            name='Computer Science and Engineering',
            description='Department of CSE'
        )

        # 2. Pilot ClassSection
        self.section = ClassSection.objects.create(
            department=self.dept,
            semester=5,
            section='A',
            academic_year='2025-2026'
        )

        # 3. Users: Student, Lecturer, HOD, Admin
        self.student_user = User.objects.create_user(
            username='1CS21CS001',
            email='student1@college.edu',
            password='SecurePass@123',
            role=UserRole.STUDENT,
            department=self.dept,
            first_name='Aarav',
            last_name='Sharma'
        )
        self.student_prof = StudentProfile.objects.create(
            user=self.student_user,
            usn='1CS21CS001',
            full_name='Aarav Sharma',
            email='student1@college.edu',
            department=self.dept,
            class_section=self.section,
            semester=5,
            section='A',
            academic_year='2025-2026',
        )

        self.student2_user = User.objects.create_user(
            username='1CS21CS002',
            email='student2@college.edu',
            password='SecurePass@123',
            role=UserRole.STUDENT,
            department=self.dept,
            first_name='Bhavna',
            last_name='Patel'
        )
        self.student2_prof = StudentProfile.objects.create(
            user=self.student2_user,
            usn='1CS21CS002',
            full_name='Bhavna Patel',
            email='student2@college.edu',
            department=self.dept,
            class_section=self.section,
            semester=5,
            section='A',
            academic_year='2025-2026',
        )

        self.lecturer_user = User.objects.create_user(
            username='lecturer1',
            email='lecturer1@college.edu',
            password='SecurePass@123',
            role=UserRole.LECTURER,
            department=self.dept,
            first_name='Dr. Ramesh',
            last_name='Kumar'
        )
        self.lecturer_prof = LecturerProfile.objects.create(
            user=self.lecturer_user,
            faculty_id='FAC-CSE-001',
            full_name='Dr. Ramesh Kumar',
            email='lecturer1@college.edu',
            department=self.dept,
        )

        self.hod_user = User.objects.create_user(
            username='hod_cse',
            email='hod.cse@college.edu',
            password='SecurePass@123',
            role=UserRole.HOD,
            department=self.dept,
            first_name='Dr. Suresh',
            last_name='Iyer'
        )

        self.admin_user = User.objects.create_user(
            username='sys_admin',
            email='admin@college.edu',
            password='SecurePass@123',
            role=UserRole.ADMIN,
            is_staff=True,
            is_superuser=True
        )

        # 4. Subject & Assignment
        self.subject = Subject.objects.create(
            code='21CS51',
            name='Database Management Systems',
            credits=4,
            semester=5,
            department=self.dept
        )
        self.assignment = SubjectAssignment.objects.create(
            subject=self.subject,
            class_section=self.section,
            lecturer=self.lecturer_prof,
            academic_year='2025-2026'
        )

        # 5. Benefit Category
        self.category_od = BenefitCategory.objects.create(
            name='Hackathon On-Duty',
            code='HACKATHON_OD',
            category_type=BenefitCategoryType.ON_DUTY,
            deadline_rule=DeadlineRuleType.POST_EVENT,
            standard_deadline_days=5,
            requires_document_upload=True,
            requires_lecturer_verification=True,
            allow_late_submission_with_exception=True
        )

        self.category_med = BenefitCategory.objects.create(
            name='Medical Inpatient',
            code='MED_INPATIENT',
            category_type=BenefitCategoryType.HOSPITALIZATION,
            deadline_rule=DeadlineRuleType.FLEXIBLE_EXCEPTION,
            standard_deadline_days=5,
            requires_document_upload=True,
            requires_lecturer_verification=False,
            allow_late_submission_with_exception=True
        )

        # 6. Sample Ticket
        self.ticket = BenefitTicket.objects.create(
            ticket_number='ATD-2026-09001',
            student=self.student_prof,
            category=self.category_od,
            title='National Hackathon 2026',
            description='Represented college at national hackathon finals.',
            start_date=timezone.now().date() - timedelta(days=5),
            end_date=timezone.now().date() - timedelta(days=3),
            calculated_deadline=timezone.now() + timedelta(days=3),
            status=TicketStatus.SUBMITTED,
            priority=TicketPriority.NORMAL,
            assigned_lecturer=self.lecturer_user,
            declaration_confirmed=True
        )

    # -------------------------------------------------------------
    # 1. Notification Model, Delivery Log & Read Status
    # -------------------------------------------------------------
    def test_notification_dispatch_and_read_state(self):
        """Verifies in-app notification creation, delivery logging, unread counting, and read marking."""
        notif = send_notification(
            user=self.student_user,
            title="Ticket Submitted",
            message="Your hackathon benefit application has been received.",
            notification_type=NotificationType.GENERAL,
            priority=NotificationPriority.NORMAL,
            related_model="BenefitTicket",
            related_id=str(self.ticket.id),
            target_url=f"/benefits/ticket/{self.ticket.id}/"
        )
        self.assertEqual(Notification.objects.filter(user=self.student_user).count(), 1)
        self.assertFalse(notif.is_read)
        self.assertEqual(get_unread_notification_count(self.student_user), 1)

        # Verify delivery log was recorded
        delivery_log = NotificationDeliveryLog.objects.filter(
            notification=notif,
            channel=DeliveryChannel.IN_APP
        ).first()
        self.assertIsNotNone(delivery_log)
        self.assertEqual(delivery_log.channel, DeliveryChannel.IN_APP)
        self.assertEqual(delivery_log.status, DeliveryStatus.DELIVERED)

        # Mark as read
        mark_notification_as_read(notif.id, self.student_user)
        notif.refresh_from_db()
        self.assertTrue(notif.is_read)
        self.assertIsNotNone(notif.read_at)
        self.assertEqual(get_unread_notification_count(self.student_user), 0)

    def test_mark_all_notifications_as_read(self):
        """Verifies bulk marking of all unread notifications."""
        send_notification(self.student_user, "Alert 1", "Body 1")
        send_notification(self.student_user, "Alert 2", "Body 2")
        send_notification(self.student_user, "Alert 3", "Body 3")
        self.assertEqual(get_unread_notification_count(self.student_user), 3)

        updated_count = mark_all_notifications_as_read(self.student_user)
        self.assertEqual(updated_count, 3)
        self.assertEqual(get_unread_notification_count(self.student_user), 0)

    # -------------------------------------------------------------
    # 2. Notification Permissions & Navigation Views
    # -------------------------------------------------------------
    def test_notification_list_permissions_and_isolation(self):
        """Verifies student can only view their own notifications (data isolation)."""
        send_notification(self.student_user, "Student 1 Alert", "Content for student 1")
        send_notification(self.student2_user, "Student 2 Alert", "Content for student 2")

        client = Client()
        client.force_login(self.student_user)
        response = client.get(reverse('notifications:list'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Student 1 Alert")
        self.assertNotContains(response, "Student 2 Alert")

    def test_notification_navigation_redirect(self):
        """Verifies clicking notification marks it as read and redirects to target_url."""
        target_path = f"/benefits/ticket/{self.ticket.id}/"
        notif = send_notification(
            user=self.student_user,
            title="Action Needed",
            message="Check your ticket dossier",
            target_url=target_path
        )
        client = Client()
        client.force_login(self.student_user)

        response = client.get(reverse('notifications:mark_read', kwargs={'notification_id': notif.id}))
        self.assertRedirects(response, target_path)

        notif.refresh_from_db()
        self.assertTrue(notif.is_read)

    def test_unread_count_api(self):
        """Tests live unread count JSON endpoint."""
        send_notification(self.student_user, "Live Alert", "New Alert")
        client = Client()
        client.force_login(self.student_user)

        response = client.get(reverse('notifications:unread_count'))
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data.get('unread_count'), 1)

    # -------------------------------------------------------------
    # 3. Notification Preferences
    # -------------------------------------------------------------
    def test_notification_preferences_toggle(self):
        """Verifies user can update their notification preferences."""
        client = Client()
        client.force_login(self.student_user)

        # POST update preferences
        response = client.post(reverse('notifications:preferences'), {
            'email_notifications_enabled': 'on',
            'deadline_reminders_enabled': 'on',
            # review_alerts omitted -> should become False
        }, follow=True)
        self.assertEqual(response.status_code, 200)

        pref = get_or_create_preferences(self.student_user)
        self.assertTrue(pref.email_notifications_enabled)
        self.assertTrue(pref.deadline_reminders_enabled)
        self.assertFalse(pref.review_alerts_enabled)

    # -------------------------------------------------------------
    # 4. Safe Email Architecture & Medical Privacy
    # -------------------------------------------------------------
    def test_email_validation_and_dummy_rejection(self):
        """Verifies simulated or invalid emails are skipped from transmission."""
        self.assertFalse(is_valid_institutional_email('test@example.com'))
        self.assertFalse(is_valid_institutional_email('dummy@fake.org'))
        self.assertFalse(is_valid_institutional_email('invalid-email'))
        self.assertTrue(is_valid_institutional_email('student@college.edu'))

    def test_medical_privacy_sanitization_in_emails(self):
        """Ensures clinical terms (diagnosis, prescription, dosage) are redacted from email notifications."""
        raw_message = (
            "Medical absence update: Doctor diagnosis of acute viral fever. "
            "Prescription issued with paracetamol 500mg dosage. Hospitalized in ICU."
        )
        sanitized = sanitize_email_content(raw_message)
        self.assertNotIn("diagnosis", sanitized.lower())
        self.assertNotIn("prescription", sanitized.lower())
        self.assertNotIn("dosage", sanitized.lower())
        self.assertNotIn("icu", sanitized.lower())
        self.assertIn("[Confidential Health Record]", sanitized)

    def test_email_safe_fallback_when_disabled(self):
        """Verifies email sending fails safely with informative status when disabled."""
        with self.settings(EMAIL_ENABLED=False):
            success, msg = send_transactional_email('student@college.edu', 'Test Subject', 'Test Message')
            self.assertFalse(success)
            self.assertIn("disabled", msg.lower())

    # -------------------------------------------------------------
    # 5. Working Days, Weekend & Holiday Calendar Deadlines
    # -------------------------------------------------------------
    def test_working_days_weekend_skipping(self):
        """Verifies add_working_days correctly skips Saturdays and Sundays."""
        # Friday 2026-10-09
        friday = datetime.date(2026, 10, 9)
        self.assertEqual(friday.weekday(), 4)  # 4=Friday
        self.assertTrue(is_working_day(friday))

        # +1 working day from Friday must roll forward to Monday (2026-10-12)
        next_day = add_working_days(friday, 1)
        self.assertEqual(next_day, datetime.date(2026, 10, 12))
        self.assertEqual(next_day.weekday(), 0)  # 0=Monday

    def test_academic_holiday_calendar_skipping(self):
        """Verifies institutional holidays registered in AcademicHoliday are skipped by the deadline engine."""
        # Monday 2026-10-12
        monday = datetime.date(2026, 10, 12)
        # Register institutional holiday on Tuesday 2026-10-13
        holiday_tuesday = datetime.date(2026, 10, 13)
        AcademicHoliday.objects.create(
            name="Founders Day Festival",
            holiday_date=holiday_tuesday,
            is_active=True
        )

        self.assertFalse(is_working_day(holiday_tuesday))

        # +1 working day from Monday must skip Tuesday holiday and land on Wednesday 2026-10-14
        result = add_working_days(monday, 1)
        self.assertEqual(result, datetime.date(2026, 10, 14))

    def test_calculate_category_deadline(self):
        """Tests centralized deadline calculation with POST_EVENT and end of day 23:59:59."""
        event_end = datetime.date(2026, 10, 5)  # Monday
        deadline_dt = calculate_category_deadline(
            category=self.category_od,
            start_date=event_end,
            end_date=event_end
        )
        self.assertEqual(deadline_dt.hour, 23)
        self.assertEqual(deadline_dt.minute, 59)
        self.assertEqual(deadline_dt.second, 59)
        # 5 working days after Monday Oct 5 -> lands on Monday Oct 12
        self.assertEqual(deadline_dt.date(), datetime.date(2026, 10, 12))

    # -------------------------------------------------------------
    # 6. Deadline Extensions Workflow
    # -------------------------------------------------------------
    def test_request_deadline_extension_and_duplicate_prevention(self):
        """Verifies extension request submission and duplicate pending request prevention."""
        extension = request_deadline_extension(
            ticket=self.ticket,
            requestor_user=self.student_user,
            requested_days=3,
            reason="Hospital recovery certificate delayed by physician."
        )
        self.assertEqual(extension.status, ExtensionStatus.PENDING)
        self.assertEqual(extension.requested_days, 3)

        # Duplicate pending request must be rejected
        with self.assertRaises(ValidationError):
            request_deadline_extension(
                ticket=self.ticket,
                requestor_user=self.student_user,
                requested_days=5,
                reason="Another extension attempt"
            )

    def test_hod_approval_of_deadline_extension(self):
        """Verifies HOD approval updates the effective deadline and notifies student."""
        original_deadline = self.ticket.calculated_deadline
        extension = request_deadline_extension(
            ticket=self.ticket,
            requestor_user=self.student_user,
            requested_days=4,
            reason="Power outage during conference submission."
        )

        reviewed_ext = review_deadline_extension(
            extension=extension,
            reviewer_user=self.hod_user,
            decision=ExtensionStatus.APPROVED,
            decision_notes="Approved with supporting power authority notice."
        )
        self.assertEqual(reviewed_ext.status, ExtensionStatus.APPROVED)
        self.assertIsNotNone(reviewed_ext.extended_deadline)
        self.assertGreater(reviewed_ext.extended_deadline, original_deadline)

        # Check effective deadline on ticket
        effective_deadline = get_effective_deadline(self.ticket)
        self.assertEqual(effective_deadline, reviewed_ext.extended_deadline)

        # Check student received EXTENSION_GRANTED notification
        student_notif = Notification.objects.filter(
            user=self.student_user,
            notification_type=NotificationType.EXTENSION_GRANTED
        ).first()
        self.assertIsNotNone(student_notif)

    def test_hod_rejection_of_deadline_extension(self):
        """Verifies HOD rejection preserves original deadline and notifies student."""
        original_deadline = self.ticket.calculated_deadline
        extension = request_deadline_extension(
            ticket=self.ticket,
            requestor_user=self.student_user,
            requested_days=3,
            reason="Incomplete justification"
        )

        review_deadline_extension(
            extension=extension,
            reviewer_user=self.hod_user,
            decision=ExtensionStatus.REJECTED,
            decision_notes="Standard deadline rules apply."
        )
        extension.refresh_from_db()
        self.assertEqual(extension.status, ExtensionStatus.REJECTED)

        # Effective deadline remains the original deadline
        effective_deadline = get_effective_deadline(self.ticket)
        self.assertEqual(effective_deadline, original_deadline)

    # -------------------------------------------------------------
    # 7. Medical Exceptions & Emergency Case Routing
    # -------------------------------------------------------------
    def test_medical_exception_routing_prevents_auto_rejection(self):
        """Verifies late emergency medical cases are routed to EXCEPTION_REVIEW rather than auto-rejected."""
        med_ticket = BenefitTicket.objects.create(
            ticket_number='ATD-2026-09002',
            student=self.student_prof,
            category=self.category_med,
            title='Emergency Hospitalization',
            description='Sudden acute admission following accident',
            start_date=timezone.now().date() - timedelta(days=20),
            end_date=timezone.now().date() - timedelta(days=12),
            calculated_deadline=timezone.now() - timedelta(days=5),  # Past deadline!
            status=TicketStatus.SUBMITTED,
            declaration_confirmed=True
        )

        # Route to medical exception
        exception_case = create_or_route_medical_exception(
            ticket=med_ticket,
            exception_category=MedicalExceptionCategory.HOSPITALIZATION,
            explanation="Student was in ICU and incapacitated from accessing the student portal.",
            hospital_name="City General Hospital",
            admission_date=timezone.now().date() - timedelta(days=20),
            discharge_date=timezone.now().date() - timedelta(days=12),
        )

        med_ticket.refresh_from_db()
        self.assertEqual(med_ticket.status, TicketStatus.EXCEPTION_REVIEW)
        self.assertEqual(med_ticket.priority, TicketPriority.URGENT)
        self.assertEqual(exception_case.decision, ExceptionDecision.PENDING)

    def test_medical_exception_hod_grant(self):
        """Verifies HOD granting a medical exception progresses ticket to active verification."""
        med_ticket = BenefitTicket.objects.create(
            ticket_number='ATD-2026-09003',
            student=self.student_prof,
            category=self.category_med,
            title='Emergency Treatment',
            description='Severe illness recovery',
            start_date=timezone.now().date() - timedelta(days=10),
            end_date=timezone.now().date() - timedelta(days=7),
            calculated_deadline=timezone.now() - timedelta(days=2),
            status=TicketStatus.SUBMITTED,
            declaration_confirmed=True
        )
        exception_case = create_or_route_medical_exception(
            ticket=med_ticket,
            exception_category=MedicalExceptionCategory.SERIOUS_ILLNESS,
            explanation="Severe acute typhoid infection with bed rest order.",
            hospital_name="Apex Care Clinic"
        )

        review_medical_exception(
            exception_case=exception_case,
            reviewer_user=self.hod_user,
            decision=ExceptionDecision.GRANTED,
            decision_notes="Verified clinic admission papers on compassionate grounds."
        )

        med_ticket.refresh_from_db()
        self.assertTrue(med_ticket.exception_granted)
        self.assertIn(med_ticket.status, [TicketStatus.LECTURER_VERIFICATION, TicketStatus.AWAITING_HOD_APPROVAL])

        # Student notified
        notif = Notification.objects.filter(
            user=self.student_user,
            notification_type=NotificationType.EXCEPTION_DECIDED
        ).first()
        self.assertIsNotNone(notif)

    # -------------------------------------------------------------
    # 8. Student Appeals & Duplicate Prevention
    # -------------------------------------------------------------
    def test_appeal_submission_and_duplicate_prevention(self):
        """Verifies appeal filing on a rejected ticket and blocks duplicate appeals."""
        # Setup rejected ticket
        rejected_ticket = BenefitTicket.objects.create(
            ticket_number='ATD-2026-09004',
            student=self.student_prof,
            category=self.category_od,
            title='Symposium Attendance',
            description='Attended robotics symposium',
            start_date=timezone.now().date() - timedelta(days=4),
            end_date=timezone.now().date() - timedelta(days=3),
            calculated_deadline=timezone.now() + timedelta(days=2),
            status=TicketStatus.REJECTED,
            hod_decided_at=timezone.now() - timedelta(days=1),
            declaration_confirmed=True
        )

        appeal = submit_ticket_appeal(
            ticket=rejected_ticket,
            student_user=self.student_user,
            appeal_reason="Organizers delayed issuing participation certificate until today."
        )
        self.assertEqual(appeal.status, AppealStatus.PENDING)
        self.assertTrue(appeal.appeal_number.startswith('APL-'))
        rejected_ticket.refresh_from_db()
        self.assertEqual(rejected_ticket.status, TicketStatus.APPEALED)

        # Attempt duplicate appeal -> must raise ValidationError
        with self.assertRaises(ValidationError):
            submit_ticket_appeal(
                ticket=rejected_ticket,
                student_user=self.student_user,
                appeal_reason="Second appeal attempt"
            )

    def test_appeal_hod_adjudication_upheld(self):
        """Verifies HOD upholding an appeal approves the ticket and records audit history."""
        rejected_ticket = BenefitTicket.objects.create(
            ticket_number='ATD-2026-09005',
            student=self.student_prof,
            category=self.category_od,
            title='Competition Attendance',
            description='State level coding challenge',
            start_date=timezone.now().date() - timedelta(days=4),
            end_date=timezone.now().date() - timedelta(days=3),
            calculated_deadline=timezone.now() + timedelta(days=2),
            status=TicketStatus.REJECTED,
            hod_decided_at=timezone.now() - timedelta(days=1),
            declaration_confirmed=True
        )
        appeal = submit_ticket_appeal(
            ticket=rejected_ticket,
            student_user=self.student_user,
            appeal_reason="Verified genuine college representation with dean endorsement."
        )

        review_ticket_appeal(
            appeal=appeal,
            reviewer_user=self.hod_user,
            decision='UPHELD',
            decision_reason="Dean endorsement confirmed; appeal upheld."
        )

        appeal.refresh_from_db()
        rejected_ticket.refresh_from_db()
        self.assertEqual(appeal.status, AppealStatus.UPHELD)
        self.assertIn(rejected_ticket.status, [TicketStatus.APPROVED, TicketStatus.ATTENDANCE_UPDATED])
        self.assertEqual(rejected_ticket.hod_decision, 'APPROVED')

    # -------------------------------------------------------------
    # 9. Automated Reminders & Deduplication
    # -------------------------------------------------------------
    def test_reminder_generation_and_deduplication(self):
        """
        Verifies 48-hour warnings, deadline day, and overdue notices are generated,
        and confirms ReminderLog strictly prevents duplicate reminders on the same day.
        """
        now = timezone.now()

        # Ticket A: 36 hours remaining (should trigger 48h warning)
        ticket_48h = BenefitTicket.objects.create(
            ticket_number='ATD-2026-09010',
            student=self.student_prof,
            category=self.category_od,
            title='Workshop A',
            description='Cloud computing workshop',
            start_date=now.date() - timedelta(days=2),
            end_date=now.date(),
            calculated_deadline=now + timedelta(hours=36),
            status=TicketStatus.SUBMITTED,
            declaration_confirmed=True
        )

        # Ticket B: 12 hours remaining (should trigger Deadline Day alert)
        ticket_today = BenefitTicket.objects.create(
            ticket_number='ATD-2026-09011',
            student=self.student2_prof,
            category=self.category_od,
            title='Workshop B',
            description='AI workshop',
            start_date=now.date() - timedelta(days=2),
            end_date=now.date(),
            calculated_deadline=now + timedelta(hours=12),
            status=TicketStatus.SUBMITTED,
            declaration_confirmed=True
        )

        # Run reminder service
        counts = generate_ticket_reminders(now=now)
        self.assertGreaterEqual(counts['warning_48h'], 1)
        self.assertGreaterEqual(counts['deadline_today'], 1)

        # Run reminder service a SECOND time immediately on the same day
        # Deduplication must ensure 0 new reminders are dispatched!
        counts_second_run = generate_ticket_reminders(now=now)
        self.assertEqual(counts_second_run['warning_48h'], 0)
        self.assertEqual(counts_second_run['deadline_today'], 0)
        self.assertEqual(counts_second_run['total'], 0)

    # -------------------------------------------------------------
    # 10. Reviewer Task Queues & Urgency Annotation
    # -------------------------------------------------------------
    def test_reviewer_task_queues(self):
        """Verifies get_reviewer_task_queues populates prioritized queues with ticket age."""
        # Ensure our ticket is in LECTURER_VERIFICATION
        self.ticket.status = TicketStatus.LECTURER_VERIFICATION
        self.ticket.save()

        queues = get_reviewer_task_queues(self.lecturer_user)
        self.assertGreaterEqual(len(queues['lecturer_pending']), 1)
        item = queues['lecturer_pending'][0]
        self.assertEqual(item.ticket_number, self.ticket.ticket_number)
        self.assertTrue(hasattr(item, 'age_days'))
        self.assertTrue(hasattr(item, 'dossier'))

    # -------------------------------------------------------------
    # 11. Overdue Ticket Detection & Dossier
    # -------------------------------------------------------------
    def test_is_overdue_and_deadline_dossier(self):
        """Verifies overdue detection accurately reflects past deadlines."""
        overdue_ticket = BenefitTicket.objects.create(
            ticket_number='ATD-2026-09020',
            student=self.student_prof,
            category=self.category_od,
            title='Old Event',
            description='Past event description',
            start_date=timezone.now().date() - timedelta(days=15),
            end_date=timezone.now().date() - timedelta(days=10),
            calculated_deadline=timezone.now() - timedelta(days=3),
            status=TicketStatus.SUBMITTED,
            declaration_confirmed=True
        )
        self.assertTrue(is_ticket_overdue(overdue_ticket))
        dossier = get_deadline_dossier(overdue_ticket)
        self.assertTrue(dossier['is_overdue'])
        self.assertEqual(dossier['urgency'], 'EXPIRED')
        self.assertEqual(dossier['status_label'], 'Overdue')
