import os
from datetime import timedelta
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone
from accounts.models import User, UserRole
from core.models import Department
from academic.models import (
    ClassSection, StudentProfile, LecturerProfile,
    Subject, SubjectAssignment, EnrollmentStatus
)
from attendance.models import (
    AttendancePolicy, ClassSession, AttendanceRecord,
    AttendanceCorrectionRequest, PhysicalAttendance,
    AdjustmentStatus, SessionStatus, CorrectionStatus,
    CalculationRule, SessionType
)
from benefits.models import (
    BenefitCategory, BenefitCategoryType, DeadlineRuleType,
    BenefitTicket, TicketStatus, TicketPriority,
    TicketDocument, TicketTimeline, AttendanceAdjustment,
    TicketNotification
)
from benefits.services.ticket_service import calculate_deadline
from events.models import (
    Event, EventStatus, EventType, EventApprovalStatus,
    EventImportBatch, EventParticipant, ImportFileType,
    ImportProcessingStatus, MatchingStatus, ParticipantSource,
    VerificationStatus
)
import pymupdf as fitz
from django.core.files.base import ContentFile
from medical.models import (
    MedicalDocument, MedicalDocumentType, OCRProcessingStatus,
    HumanVerificationStatus, MedicalAccessAction, MedicalAccessLog
)
from medical.services.document_service import compute_file_hash
from medical.services.pdf_generator import generate_medical_transcription_pdf
from integrity.models import (
    DocumentAnomalyReport, OfficialAccreditationCertificate,
    RiskVerificationStatus, AnomalySeverity, HumanReviewOutcome,
    CertificateStatus, IntegrityAuditLog
)
from integrity.services.certificate_service import issue_official_certificate
from integrity.services.verification_engine import analyze_document_integrity, generate_anomaly_report_id


class Command(BaseCommand):
    help = "Seed AttendSync with pilot department, demo accounts, academic structure, and attendance data."

    def add_arguments(self, parser):
        parser.add_argument(
            '--reset',
            action='store_true',
            help='Delete existing demo accounts before seeding',
        )

    @transaction.atomic
    def handle(self, *args, **options):
        self.stdout.write(self.style.NOTICE("Initializing AttendSync Phase 3 Demo Data Seeder..."))

        # 1. Create or retrieve pilot Department
        dept, created = Department.objects.get_or_create(
            code="CSE",
            defaults={
                "name": "Computer Science & Engineering",
                "description": "Department of Computer Science & Engineering (Pilot Phase Rollout)",
                "is_active": True,
            }
        )
        if created:
            self.stdout.write(self.style.SUCCESS(f"Created pilot department: {dept}"))
        else:
            self.stdout.write(self.style.NOTICE(f"Using existing department: {dept}"))

        # 2. Pilot Class Section
        class_sec, _ = ClassSection.objects.get_or_create(
            department=dept,
            semester=5,
            section="A",
            academic_year="2025-2026",
            defaults={"is_active": True}
        )
        self.stdout.write(self.style.SUCCESS(f"Established class section: {class_sec}"))

        # 3. Pilot Subjects
        subjects_data = [
            {"code": "CS501", "name": "Database Management Systems", "credits": 4, "semester": 5},
            {"code": "CS502", "name": "Computer Networks", "credits": 4, "semester": 5},
            {"code": "CS503", "name": "Automata Theory & Computability", "credits": 3, "semester": 5},
            {"code": "CS504", "name": "Web Technology & its Applications", "credits": 3, "semester": 5},
        ]
        subjects = {}
        for s_data in subjects_data:
            subj, _ = Subject.objects.get_or_create(
                code=s_data["code"],
                department=dept,
                defaults={
                    "name": s_data["name"],
                    "credits": s_data["credits"],
                    "semester": s_data["semester"],
                    "is_active": True,
                }
            )
            subjects[s_data["code"]] = subj
        self.stdout.write(self.style.SUCCESS(f"Configured {len(subjects)} departmental subjects."))

        # 4. User Accounts Setup
        admin_pass = os.getenv("DEMO_ADMIN_PASSWORD", "AdminPass@123")
        hod_pass = os.getenv("DEMO_HOD_PASSWORD", "HodPass@123")
        lecturer_pass = os.getenv("DEMO_LECTURER_PASSWORD", "LecturerPass@123")
        coord_pass = os.getenv("DEMO_COORD_PASSWORD", "CoordPass@123")
        student_pass = os.getenv("DEMO_STUDENT_PASSWORD", "StudentPass@123")

        demo_users = [
            {
                "username": "admin",
                "full_name": "Chief Campus Administrator",
                "email": "admin@college.edu",
                "role": UserRole.ADMIN,
                "department": dept,
                "password": admin_pass,
                "is_superuser": True,
                "is_staff": True,
                "is_active": True,
            },
            {
                "username": "hod_cse",
                "full_name": "Dr. K. S. Sridhar",
                "email": "hod.cse@college.edu",
                "role": UserRole.HOD,
                "department": dept,
                "faculty_id": "FAC-HOD-01",
                "password": hod_pass,
                "is_active": True,
            },
            {
                "username": "lecturer1",
                "full_name": "Prof. Rajesh Kumar",
                "email": "rajesh.k@college.edu",
                "role": UserRole.LECTURER,
                "department": dept,
                "faculty_id": "FAC-CSE-101",
                "password": lecturer_pass,
                "is_active": True,
            },
            {
                "username": "coordinator1",
                "full_name": "Prof. Anita Sharma",
                "email": "anita.s@college.edu",
                "role": UserRole.EVENT_COORDINATOR,
                "department": dept,
                "faculty_id": "FAC-EVT-201",
                "password": coord_pass,
                "is_active": True,
            },
            {
                "username": "1CS21CS001",
                "full_name": "Aarav Sharma",
                "email": "aarav.1cs21cs001@college.edu",
                "role": UserRole.STUDENT,
                "department": dept,
                "usn": "1CS21CS001",
                "password": student_pass,
                "is_active": True,
            },
            {
                "username": "1CS21CS002",
                "full_name": "Bhavana Gowda",
                "email": "bhavana.1cs21cs002@college.edu",
                "role": UserRole.STUDENT,
                "department": dept,
                "usn": "1CS21CS002",
                "password": student_pass,
                "is_active": True,
            },
            {
                "username": "1CS21CS003",
                "full_name": "Chirag Reddy",
                "email": "chirag.1cs21cs003@college.edu",
                "role": UserRole.STUDENT,
                "department": dept,
                "usn": "1CS21CS003",
                "password": student_pass,
                "is_active": True,
            },
            {
                "username": "1CS21CS999",
                "full_name": "Inactive Account Demo",
                "email": "inactive.test@college.edu",
                "role": UserRole.STUDENT,
                "department": dept,
                "usn": "1CS21CS999",
                "password": student_pass,
                "is_active": False,
            },
        ]

        user_objects = {}
        for u_data in demo_users:
            raw_password = u_data.pop("password")
            username = u_data["username"]

            user = User.objects.filter(username=username).first()
            if user:
                for key, val in u_data.items():
                    setattr(user, key, val)
                user.set_password(raw_password)
                user.save()
            else:
                user = User.objects.create(**u_data)
                user.set_password(raw_password)
                user.save()

            user_objects[username] = user

        # 5. Link Student Profiles
        student_profiles = {}
        students_info = [
            ("1CS21CS001", EnrollmentStatus.ENROLLED, True, "9876543210"),
            ("1CS21CS002", EnrollmentStatus.ENROLLED, True, "9876543211"),
            ("1CS21CS003", EnrollmentStatus.ENROLLED, True, "9876543212"),
            ("1CS21CS999", EnrollmentStatus.SUSPENDED, False, "9876543299"),
        ]
        for usn, status, is_act, phone in students_info:
            u = user_objects.get(usn)
            if u:
                sp, _ = StudentProfile.objects.update_or_create(
                    usn=usn,
                    defaults={
                        "user": u,
                        "full_name": u.full_name,
                        "email": u.email,
                        "phone": phone,
                        "department": dept,
                        "class_section": class_sec,
                        "semester": 5,
                        "section": "A",
                        "academic_year": "2025-2026",
                        "enrollment_status": status,
                        "is_active": is_act,
                    }
                )
                student_profiles[usn] = sp

        # 6. Link Lecturer Profiles
        lec_user = user_objects.get("lecturer1")
        lec_prof = None
        if lec_user:
            lec_prof, _ = LecturerProfile.objects.update_or_create(
                faculty_id="FAC-CSE-101",
                defaults={
                    "user": lec_user,
                    "full_name": lec_user.full_name,
                    "email": lec_user.email,
                    "phone": "9845012345",
                    "department": dept,
                    "designation": "Assistant Professor",
                    "is_active": True,
                }
            )

        hod_user = user_objects.get("hod_cse")
        hod_prof = None
        if hod_user:
            hod_prof, _ = LecturerProfile.objects.update_or_create(
                faculty_id="FAC-HOD-01",
                defaults={
                    "user": hod_user,
                    "full_name": hod_user.full_name,
                    "email": hod_user.email,
                    "phone": "9845098765",
                    "department": dept,
                    "designation": "Professor & HOD",
                    "is_active": True,
                }
            )

        # 7. Subject Assignments
        admin_user = user_objects.get("admin")
        if lec_prof and "CS501" in subjects:
            SubjectAssignment.objects.get_or_create(
                subject=subjects["CS501"],
                class_section=class_sec,
                academic_year="2025-2026",
                defaults={
                    "lecturer": lec_prof,
                    "assigned_by": admin_user,
                    "is_active": True,
                }
            )
            SubjectAssignment.objects.get_or_create(
                subject=subjects["CS503"],
                class_section=class_sec,
                academic_year="2025-2026",
                defaults={
                    "lecturer": lec_prof,
                    "assigned_by": admin_user,
                    "is_active": True,
                }
            )

        if hod_prof and "CS502" in subjects:
            SubjectAssignment.objects.get_or_create(
                subject=subjects["CS502"],
                class_section=class_sec,
                academic_year="2025-2026",
                defaults={
                    "lecturer": hod_prof,
                    "assigned_by": admin_user,
                    "is_active": True,
                }
            )
            SubjectAssignment.objects.get_or_create(
                subject=subjects["CS504"],
                class_section=class_sec,
                academic_year="2025-2026",
                defaults={
                    "lecturer": hod_prof,
                    "assigned_by": admin_user,
                    "is_active": True,
                }
            )

        # 8. Department Attendance Policy
        policy, _ = AttendancePolicy.objects.update_or_create(
            department=dept,
            defaults={
                "min_attendance_pct": 85.0,
                "healthy_threshold": 90.0,
                "warning_threshold": 75.0,
                "od_calculation_rule": CalculationRule.COUNT_AS_PRESENT,
                "medical_calculation_rule": CalculationRule.EXCLUDE_FROM_DENOMINATOR,
            }
        )
        self.stdout.write(self.style.SUCCESS(f"Configured 85% Attendance Policy for {dept.code}."))

        # 9. Class Sessions & Student Attendance Records
        today = timezone.now().date()
        active_students = [sp for sp in student_profiles.values() if sp.is_active]

        # Seed realistic sessions matching college semester curriculum:
        # CS501: 28 sessions (Prof. Rajesh)
        # CS502: 28 sessions (Dr. Sridhar)
        # CS503: 27 sessions (Prof. Rajesh)
        # CS504: 30 sessions (Dr. Sridhar)
        # Total = 113 sessions
        course_plan = [
            (subjects["CS501"], lec_prof, 28, 26, [5, 18]),        # 28 conducted, Aarav present 26, absent on indices 5, 18
            (subjects["CS502"], hod_prof, 28, 23, [2, 7, 12, 19, 25]), # 28 conducted, Aarav present 23, absent on 5 indices
            (subjects["CS503"], lec_prof, 27, 25, [8, 21]),        # 27 conducted, Aarav present 25, absent on 2 indices
            (subjects["CS504"], hod_prof, 30, 27, [3, 14, 24]),     # 30 conducted, Aarav present 27, absent on 3 indices
        ]

        sample_record_for_correction = None
        total_seeded_sessions = 0

        # Reset sessions for this cohort to ensure exact session counts
        ClassSession.objects.filter(department=dept, class_section=class_sec).delete()

        for subj, prof, num_sessions, aarav_present_target, aarav_absent_indices in course_plan:
            for s_idx in range(num_sessions):
                # Spread dates over past 60 days
                days_ago = max(1, 60 - int((s_idx * 55) / max(1, num_sessions - 1)))
                s_date = today - timedelta(days=days_ago)
                period = (s_idx % 4) + 1

                sess, _ = ClassSession.objects.get_or_create(
                    department=dept,
                    subject=subj,
                    class_section=class_sec,
                    date=s_date,
                    period_number=period,
                    defaults={
                        "lecturer": prof,
                        "session_type": SessionType.REGULAR if period != 4 else SessionType.LAB,
                        "status": SessionStatus.CONDUCTED,
                        "created_by": prof.user,
                    }
                )
                total_seeded_sessions += 1

                # Record attendance for active students
                for stu in active_students:
                    if stu.usn == "1CS21CS001":
                        # Aarav: Exactly matches 101/113 total
                        is_absent = s_idx in aarav_absent_indices
                        phys = PhysicalAttendance.ABSENT if is_absent else PhysicalAttendance.PRESENT
                        adj = AdjustmentStatus.NONE
                        reason = ""

                        # 1 Approved OD on CS501 session 18, 1 Excused Medical on CS502 session 12
                        if subj.code == "CS501" and s_idx == 18:
                            adj = AdjustmentStatus.APPROVED_OD
                            reason = "National Hackathon 2026 Participation"
                        elif subj.code == "CS502" and s_idx == 12:
                            adj = AdjustmentStatus.EXCUSED_MEDICAL
                            reason = "Hospitalization & Medical Certificate Verified"

                        rec, _ = AttendanceRecord.objects.update_or_create(
                            session=sess,
                            student=stu,
                            defaults={
                                "physical_status": phys,
                                "adjustment_status": adj,
                                "adjustment_reason": reason,
                                "adjustment_by": hod_user if adj != AdjustmentStatus.NONE else None,
                                "adjustment_at": timezone.now() if adj != AdjustmentStatus.NONE else None,
                            }
                        )

                    elif stu.usn == "1CS21CS002":
                        # Bhavana: Exemplary 100% attendance
                        rec, _ = AttendanceRecord.objects.update_or_create(
                            session=sess,
                            student=stu,
                            defaults={"physical_status": PhysicalAttendance.PRESENT}
                        )

                    elif stu.usn == "1CS21CS003":
                        # Chirag: Critical shortage (~65% attendance)
                        is_absent = (s_idx % 3 == 0)
                        phys = PhysicalAttendance.ABSENT if is_absent else PhysicalAttendance.PRESENT
                        rec, _ = AttendanceRecord.objects.update_or_create(
                            session=sess,
                            student=stu,
                            defaults={"physical_status": phys}
                        )
                        if subj.code == "CS501" and s_idx == 0:
                            sample_record_for_correction = rec

        # 10. Sample Pending Attendance Correction Request for HOD approval
        if sample_record_for_correction and lec_user:
            AttendanceCorrectionRequest.objects.get_or_create(
                record=sample_record_for_correction,
                defaults={
                    "session": sample_record_for_correction.session,
                    "student": sample_record_for_correction.student,
                    "requested_by": lec_user,
                    "previous_status": sample_record_for_correction.physical_status,
                    "requested_status": PhysicalAttendance.PRESENT,
                    "reason": "Student was physically present in lab practical but mistakenly marked absent on initial paper roll call.",
                    "status": CorrectionStatus.PENDING,
                }
            )
            self.stdout.write(self.style.SUCCESS("Created sample pending correction request for HOD review."))

        # 11. Phase 4: Benefit Categories and Realistic Tickets
        categories_data = [
            {
                "name": "Hackathon & Competitions",
                "code": "HACKATHON",
                "category_type": BenefitCategoryType.ON_DUTY,
                "description": "National and state-level technical hackathons, coding contests, and robotics cups.",
                "standard_deadline_days": 5,
                "deadline_rule": DeadlineRuleType.POST_EVENT,
                "requires_lecturer_verification": True,
                "requires_document_upload": True,
                "max_days_allowed_per_semester": 10,
                "allow_late_submission_with_exception": True,
            },
            {
                "name": "Technical Workshop & Training",
                "code": "WORKSHOP",
                "category_type": BenefitCategoryType.ON_DUTY,
                "description": "Authorized technical training, industry workshops, and hands-on bootcamps.",
                "standard_deadline_days": 3,
                "deadline_rule": DeadlineRuleType.POST_EVENT,
                "requires_lecturer_verification": True,
                "requires_document_upload": True,
                "max_days_allowed_per_semester": 8,
                "allow_late_submission_with_exception": True,
            },
            {
                "name": "Medical Outpatient Absence",
                "code": "MED_LEAVE",
                "category_type": BenefitCategoryType.MEDICAL,
                "description": "Short medical leave supported by registered doctor certificate and prescription.",
                "standard_deadline_days": 5,
                "deadline_rule": DeadlineRuleType.POST_RETURN,
                "requires_lecturer_verification": True,
                "requires_document_upload": True,
                "max_days_allowed_per_semester": 12,
                "allow_late_submission_with_exception": True,
            },
            {
                "name": "Emergency Hospitalization",
                "code": "HOSPITALIZATION",
                "category_type": BenefitCategoryType.HOSPITALIZATION,
                "description": "Inpatient hospitalization, severe medical emergency, or surgical recovery.",
                "standard_deadline_days": 10,
                "deadline_rule": DeadlineRuleType.FLEXIBLE_EXCEPTION,
                "requires_lecturer_verification": False,
                "requires_document_upload": True,
                "max_days_allowed_per_semester": 20,
                "allow_late_submission_with_exception": True,
            },
            {
                "name": "University Sports & Cultural Events",
                "code": "SPORTS_CULTURE",
                "category_type": BenefitCategoryType.ON_DUTY,
                "description": "Representing the college/university in inter-collegiate sports and cultural festivals.",
                "standard_deadline_days": 4,
                "deadline_rule": DeadlineRuleType.POST_EVENT,
                "requires_lecturer_verification": True,
                "requires_document_upload": True,
                "max_days_allowed_per_semester": 10,
                "allow_late_submission_with_exception": True,
            },
            {
                "name": "Conference / Symposium Presentation",
                "code": "CONF_SYMPOSIUM",
                "category_type": BenefitCategoryType.ON_DUTY,
                "description": "Presenting peer-reviewed research papers or chairing symposium panels.",
                "standard_deadline_days": 5,
                "deadline_rule": DeadlineRuleType.PRE_EVENT,
                "requires_lecturer_verification": True,
                "requires_document_upload": True,
                "max_days_allowed_per_semester": 7,
                "allow_late_submission_with_exception": True,
            },
        ]

        cats = {}
        for cdata in categories_data:
            cat_obj, _ = BenefitCategory.objects.get_or_create(
                code=cdata["code"],
                defaults=cdata
            )
            cats[cdata["code"]] = cat_obj
        self.stdout.write(self.style.SUCCESS(f"Seeded {len(cats)} institutional benefit categories."))

        # Create demo tickets for students
        aarav_student = StudentProfile.objects.filter(usn="1CS21CS001").first()
        chirag_student = StudentProfile.objects.filter(usn="1CS21CS003").first()

        if aarav_student and hod_user and lec_user:
            # Ticket 1: Approved Hackathon Ticket with Attendance Adjustment
            h_start = timezone.now().date() - timedelta(days=14)
            h_end = timezone.now().date() - timedelta(days=12)
            t1, t1_created = BenefitTicket.objects.get_or_create(
                ticket_number="ATD-2026-00001",
                defaults={
                    "student": aarav_student,
                    "category": cats["HACKATHON"],
                    "title": "Smart India Hackathon 2026 Grand Finale",
                    "organization_or_institution": "Ministry of Education Innovation Cell / AICTE",
                    "description": "Selected for SIH 2026 Software Edition Grand Finale held at nodal center. Team represented college.",
                    "start_date": h_start,
                    "end_date": h_end,
                    "periods_affected": "All Day Sessions",
                    "student_comments": "Secured 2nd Runner Up in FinTech theme.",
                    "declaration_confirmed": True,
                    "priority": TicketPriority.HIGH,
                    "status": TicketStatus.ATTENDANCE_UPDATED,
                    "calculated_deadline": timezone.now() + timedelta(days=10),
                    "lecturer_recommendation": "RECOMMENDED",
                    "lecturer_comments": "Verified SIH finalist credentials and team participation letter.",
                    "lecturer_reviewed_at": timezone.now() - timedelta(days=11),
                    "lecturer_reviewer": lec_user,
                    "hod_decision": "APPROVED",
                    "hod_decision_reason": "Approved official college representation in national hackathon.",
                    "hod_decided_at": timezone.now() - timedelta(days=10),
                    "hod_decision_by": hod_user,
                }
            )
            if t1_created:
                t1.affected_subjects.set(Subject.objects.filter(department=dept, semester=5))
                # Add sample timeline entries
                TicketTimeline.objects.create(
                    ticket=t1,
                    actor=aarav_student.user,
                    action="Application Submitted",
                    previous_status="DRAFT",
                    new_status="LECTURER_VERIFICATION",
                    notes="Submitted with SIH team certificate."
                )
                TicketTimeline.objects.create(
                    ticket=t1,
                    actor=lec_user,
                    action="Lecturer Verification: RECOMMENDED",
                    previous_status="LECTURER_VERIFICATION",
                    new_status="AWAITING_HOD_APPROVAL",
                    notes="Attendance verified. Student represented college."
                )
                TicketTimeline.objects.create(
                    ticket=t1,
                    actor=hod_user,
                    action="HOD Decision: APPROVED",
                    previous_status="AWAITING_HOD_APPROVAL",
                    new_status="ATTENDANCE_UPDATED",
                    notes="Approved On-Duty credit. Automatic attendance adjustment applied."
                )
                # Create attendance adjustment
                AttendanceAdjustment.objects.get_or_create(
                    ticket=t1,
                    defaults={
                        "student": aarav_student,
                        "adjustment_type": "APPROVED_OD",
                        "approved_by": hod_user,
                        "reason": "SIH 2026 Finale On-Duty Credit",
                        "start_date": h_start,
                        "end_date": h_end,
                        "affected_sessions_count": 6,
                        "policy_effect": "Non-destructive benefit: credited as Approved OD in attendance engine."
                    }
                )

            # Ticket 2: Under Review Medical Ticket
            m_start = timezone.now().date() - timedelta(days=2)
            m_end = timezone.now().date() - timedelta(days=1)
            t2, t2_created = BenefitTicket.objects.get_or_create(
                ticket_number="ATD-2026-00002",
                defaults={
                    "student": aarav_student,
                    "category": cats["MED_LEAVE"],
                    "title": "Severe Acute Bronchitis & Medical Rest",
                    "organization_or_institution": "Apollo Clinic",
                    "description": "Suffered acute bronchitis with high fever. Doctor advised 2 days complete bed rest.",
                    "start_date": m_start,
                    "end_date": m_end,
                    "periods_affected": "Full Day",
                    "declaration_confirmed": True,
                    "priority": TicketPriority.NORMAL,
                    "status": TicketStatus.AWAITING_HOD_APPROVAL,
                    "calculated_deadline": timezone.now() + timedelta(days=3),
                    "lecturer_recommendation": "RECOMMENDED",
                    "lecturer_comments": "Doctor prescription and fitness certificate verified.",
                    "lecturer_reviewed_at": timezone.now() - timedelta(hours=6),
                    "lecturer_reviewer": lec_user,
                }
            )
            if t2_created:
                t2.affected_subjects.set(Subject.objects.filter(department=dept, semester=5)[:2])
                TicketTimeline.objects.create(
                    ticket=t2,
                    actor=aarav_student.user,
                    action="Application Submitted",
                    previous_status="DRAFT",
                    new_status="AWAITING_HOD_APPROVAL",
                    notes="Medical leave submission with clinic certificate."
                )

        if chirag_student and hod_user and lec_user:
            # Ticket 3: Clarification Needed Ticket
            t3, t3_created = BenefitTicket.objects.get_or_create(
                ticket_number="ATD-2026-00003",
                defaults={
                    "student": chirag_student,
                    "category": cats["WORKSHOP"],
                    "title": "Cloud Computing Hands-on Workshop",
                    "organization_or_institution": "IEEE Bangalore Section",
                    "description": "Attended 2-day weekend cloud native architectures workshop.",
                    "start_date": timezone.now().date() - timedelta(days=6),
                    "end_date": timezone.now().date() - timedelta(days=5),
                    "declaration_confirmed": True,
                    "priority": TicketPriority.NORMAL,
                    "status": TicketStatus.NEED_CLARIFICATION,
                    "calculated_deadline": timezone.now() + timedelta(days=1),
                    "clarification_requested_notes": "Please upload the official attendance certificate signed by IEEE chair. The brochure alone is insufficient.",
                }
            )
            if t3_created:
                TicketTimeline.objects.create(
                    ticket=t3,
                    actor=lec_user,
                    action="Clarification Requested",
                    previous_status="LECTURER_VERIFICATION",
                    new_status="NEED_CLARIFICATION",
                    notes="Requested signed participation certificate."
                )

            # Ticket 4: Late Hospitalization Exception Review Ticket
            hosp_start = timezone.now().date() - timedelta(days=20)
            hosp_end = timezone.now().date() - timedelta(days=14)
            t4, t4_created = BenefitTicket.objects.get_or_create(
                ticket_number="ATD-2026-00004",
                defaults={
                    "student": chirag_student,
                    "category": cats["HOSPITALIZATION"],
                    "title": "Emergency Appendectomy Surgery & Inpatient Recovery",
                    "organization_or_institution": "Manipal Hospital",
                    "description": "Emergency acute appendicitis surgery requiring inpatient admission and 6 days post-op recovery.",
                    "start_date": hosp_start,
                    "end_date": hosp_end,
                    "declaration_confirmed": True,
                    "priority": TicketPriority.URGENT,
                    "status": TicketStatus.EXCEPTION_REVIEW,
                    "calculated_deadline": timezone.now() - timedelta(days=2),
                    "is_late_submission": True,
                    "exception_requested": True,
                    "late_submission_reason": "Emergency surgical procedure and prolonged physical recovery prevented timely submission within standard window.",
                }
            )
            if t4_created:
                TicketTimeline.objects.create(
                    ticket=t4,
                    actor=chirag_student.user,
                    action="Late Exception Application Submitted",
                    previous_status="DRAFT",
                    new_status="EXCEPTION_REVIEW",
                    notes="Emergency appendectomy surgery. Routing directly to HOD for exception consideration."
                )

        # 12. Phase 5: Event Management and Participant Verification
        coord_user = User.objects.filter(username="coordinator1").first()

        # Seed authoritative events
        sih_start = timezone.now().date() - timedelta(days=14)
        sih_end = timezone.now().date() - timedelta(days=12)

        event_sih, _ = Event.objects.get_or_create(
            code="EVT-2026-SIH01",
            defaults={
                "name": "Smart India Hackathon 2026 Grand Finale",
                "event_type": EventType.HACKATHON,
                "category": cats.get("HACKATHON"),
                "organizer": "Ministry of Education Innovation Cell / AICTE",
                "institution": "Nodal Center / VTU Regional",
                "start_date": sih_start,
                "end_date": sih_end,
                "location": "Nodal Center Auditorium, Bengaluru",
                "description": "National level 36-hour non-stop software and hardware hackathon. Student finalists represent college in FinTech theme.",
                "eligible_semesters": "3,4,5,6,7,8",
                "session_dates_periods": "Day 1 to Day 3: All Day Sessions",
                "event_status": EventStatus.COMPLETED,
                "approval_status": EventApprovalStatus.APPROVED,
                "created_by": coord_user or hod_user,
                "approved_by": hod_user,
                "approved_at": timezone.now() - timedelta(days=20),
            }
        )
        event_sih.eligible_departments.add(dept)

        ai_start = timezone.now().date() + timedelta(days=5)
        ai_end = timezone.now().date() + timedelta(days=7)
        event_ai, _ = Event.objects.get_or_create(
            code="EVT-2026-AIWS02",
            defaults={
                "name": "National AI & Cloud Computing Hands-on Workshop",
                "event_type": EventType.WORKSHOP,
                "category": cats.get("WORKSHOP"),
                "organizer": "IEEE Student Branch & Google Cloud",
                "institution": "AttendSync College of Engineering",
                "start_date": ai_start,
                "end_date": ai_end,
                "location": "Advanced Computing Lab 3",
                "description": "Comprehensive practical bootcamp covering LLM fine-tuning, container orchestration, and cloud native architectures.",
                "eligible_semesters": "5,6,7,8",
                "session_dates_periods": "Full Day Hands-on Practical",
                "event_status": EventStatus.UPCOMING,
                "approval_status": EventApprovalStatus.APPROVED,
                "created_by": coord_user or hod_user,
                "approved_by": hod_user,
                "approved_at": timezone.now() - timedelta(days=5),
            }
        )
        event_ai.eligible_departments.add(dept)

        # Seed import batch for SIH 2026
        import hashlib
        dummy_hash = hashlib.sha256(b"sih_2026_finalist_roster_data").hexdigest()

        batch_sih, batch_created = EventImportBatch.objects.get_or_create(
            batch_id="EIB-2026-00001",
            defaults={
                "event": event_sih,
                "file_name": "SIH_2026_Finalists_Roster.xlsx",
                "file_hash": dummy_hash,
                "file_type": ImportFileType.EXCEL,
                "uploaded_by": coord_user or hod_user,
                "processing_status": ImportProcessingStatus.COMMITTED,
                "total_rows": 4,
                "matched_count": 2,
                "name_mismatch_count": 1,
                "not_found_count": 1,
                "duplicate_count": 0,
                "invalid_count": 0,
                "is_certified": True,
                "certified_by": coord_user or hod_user,
                "certified_at": timezone.now() - timedelta(days=12),
                "certification_notes": "Official team finalist credentials certified through nodal center dispatch.",
                "committed_by": coord_user or hod_user,
                "committed_at": timezone.now() - timedelta(days=12),
            }
        )

        # Seed EventParticipant records for SIH
        bhavana_student = StudentProfile.objects.filter(usn="1CS21CS002").first()

        p_aarav, _ = EventParticipant.objects.get_or_create(
            event=event_sih,
            usn="1CS21CS001",
            defaults={
                "student": aarav_student,
                "student_name_in_source": "Aarav Sharma",
                "match_status": MatchingStatus.EXACT_MATCH,
                "source_batch": batch_sih,
                "participant_source": ParticipantSource.COORDINATOR_IMPORT_EXCEL,
                "participation_dates": f"{sih_start} to {sih_end}",
                "sessions": "All Day",
                "participation_role": "Finalist / Developer",
                "verification_status": VerificationStatus.VERIFIED,
                "verified_by": coord_user or hod_user,
                "verified_at": timezone.now() - timedelta(days=12),
                "comments": "Grand Finale team member.",
            }
        )

        if bhavana_student:
            EventParticipant.objects.get_or_create(
                event=event_sih,
                usn="1CS21CS002",
                defaults={
                    "student": bhavana_student,
                    "student_name_in_source": "Bhavana Gowda",
                    "match_status": MatchingStatus.EXACT_MATCH,
                    "source_batch": batch_sih,
                    "participant_source": ParticipantSource.COORDINATOR_IMPORT_EXCEL,
                    "participation_dates": f"{sih_start} to {sih_end}",
                    "sessions": "All Day",
                    "participation_role": "Team Lead",
                    "verification_status": VerificationStatus.VERIFIED,
                    "verified_by": coord_user or hod_user,
                    "verified_at": timezone.now() - timedelta(days=12),
                    "comments": "Team leader - presentation award.",
                }
            )

        if chirag_student:
            EventParticipant.objects.get_or_create(
                event=event_sih,
                usn="1CS21CS003",
                defaults={
                    "student": chirag_student,
                    "student_name_in_source": "Chirag R",
                    "match_status": MatchingStatus.NAME_MISMATCH,
                    "name_mismatch_overridden": True,
                    "source_batch": batch_sih,
                    "participant_source": ParticipantSource.COORDINATOR_IMPORT_EXCEL,
                    "participation_dates": f"{sih_start} to {sih_end}",
                    "sessions": "All Day",
                    "participation_role": "Hardware Engineer",
                    "verification_status": VerificationStatus.VERIFIED,
                    "verified_by": coord_user or hod_user,
                    "verified_at": timezone.now() - timedelta(days=12),
                    "comments": "Identity confirmed via college ID card.",
                }
            )

        # External student not found in local DB
        EventParticipant.objects.get_or_create(
            event=event_sih,
            usn="1RV21EC099",
            defaults={
                "student": None,
                "student_name_in_source": "Pooja Hegde",
                "match_status": MatchingStatus.STUDENT_NOT_FOUND,
                "source_batch": batch_sih,
                "participant_source": ParticipantSource.COORDINATOR_IMPORT_EXCEL,
                "participation_dates": f"{sih_start} to {sih_end}",
                "sessions": "All Day",
                "participation_role": "Inter-College Collaborator",
                "verification_status": VerificationStatus.FLAGGED,
                "comments": "Student belongs to external participating institution.",
            }
        )

        # Link SIH Ticket ATD-2026-00001 with Event and Participant
        if aarav_student:
            t1_obj = BenefitTicket.objects.filter(ticket_number="ATD-2026-00001").first()
            if t1_obj:
                t1_obj.linked_event = event_sih
                t1_obj.linked_participant = p_aarav
                t1_obj.is_coordinator_verified = True
                t1_obj.coordinator_verified_by = coord_user or hod_user
                t1_obj.coordinator_verified_at = timezone.now() - timedelta(days=12)
                t1_obj.coordinator_comments = "Participation certified on official SIH 2026 finalist roster."
                t1_obj.save()

        # -------------------------------------------------------------
        # 11. Phase 6: Medical Document AI & Handwriting OCR Seeding
        # -------------------------------------------------------------
        self.stdout.write(self.style.NOTICE("Seeding Phase 6 Medical Documents & Handwriting OCR..."))

        # Doc 1: Aarav Sharma - Bronchitis Prescription & Rest Certificate (MED-2026-00001)
        t2_obj = BenefitTicket.objects.filter(ticket_number="ATD-2026-00002").first()
        if t2_obj and aarav_student:
            doc1 = MedicalDocument.objects.filter(document_id="MED-2026-00001").first()
            if not doc1:
                pdf_doc = fitz.open()
                page = pdf_doc.new_page(width=595, height=842)
                page.insert_text((50, 72), "MANIPAL OUTPATIENT CLINIC — MEDICAL CERTIFICATE", fontsize=14, fontname="helv")
                page.insert_text((50, 100), f"Date: {(timezone.now().date() - timedelta(days=3)).strftime('%d/%m/%Y')}", fontsize=11, fontname="helv")
                page.insert_text((50, 130), "Patient Name: Aarav Sharma   Age/Sex: 21/M   USN: 1CS21CS001", fontsize=11, fontname="helv")
                page.insert_text((50, 160), "Doctor: Dr. B. R. Kulkarni, MD (Reg No: KMC-48291)", fontsize=11, fontname="helv")
                page.insert_text((50, 200), "Clinical Diagnosis: Acute Febrile Illness with Bronchial Congestion", fontsize=11, fontname="helv")
                page.insert_text((50, 230), f"Advised strict medical rest from {t2_obj.start_date.strftime('%d/%m/%Y')} to {t2_obj.end_date.strftime('%d/%m/%Y')}.", fontsize=11, fontname="helv")
                page.insert_text((50, 260), "Rx: Paracetamol 650mg TDS, Azithromycin 500mg OD, [Unclear cough syrup dosage]", fontsize=11, fontname="helv")
                page.insert_text((50, 320), "[Authorized Signature & Clinic Seal]", fontsize=10, fontname="helv")
                pdf_bytes = pdf_doc.tobytes()
                pdf_doc.close()

                doc1 = MedicalDocument.objects.create(
                    document_id="MED-2026-00001",
                    ticket=t2_obj,
                    student=aarav_student,
                    document_type=MedicalDocumentType.MEDICAL_CERTIFICATE,
                    original_file=ContentFile(pdf_bytes, name="aarav_bronchitis_certificate.pdf"),
                    original_filename="aarav_bronchitis_certificate.pdf",
                    file_hash=compute_file_hash(ContentFile(pdf_bytes)),
                    file_size=len(pdf_bytes),
                    version=1,
                    is_latest=True,
                    uploaded_by=aarav_student.user,
                    ocr_status=OCRProcessingStatus.LOW_CONFIDENCE,
                    ocr_provider="AttendSync Multimodal Handwriting AI",
                    ocr_confidence=84.0,
                    has_unclear_tokens=True,
                    ocr_processed_at=timezone.now() - timedelta(hours=8),
                    patient_name="Aarav Sharma",
                    patient_name_confidence=92.0,
                    document_date=timezone.now().date() - timedelta(days=3),
                    doctor_name="Dr. B. R. Kulkarni, MD",
                    doctor_name_confidence=89.0,
                    hospital_or_clinic="Manipal Outpatient Clinic, Jayanagar",
                    hospital_confidence=91.0,
                    diagnosis_wording="Acute Febrile Illness with Bronchitis [Unclear severity notes]",
                    recommended_rest_start=t2_obj.start_date,
                    recommended_rest_end=t2_obj.end_date,
                    medications_wording="Paracetamol 650mg TDS, Azithromycin 500mg OD, [Unclear cough syrup dosage]",
                    signature_stamp_detected=True,
                    raw_extracted_text=(
                        "CLINICAL CONSULTATION & FITNESS CERTIFICATE\n"
                        "Date: " + (timezone.now().date() - timedelta(days=3)).strftime('%d/%m/%Y') + "\n"
                        "Patient Name: Aarav Sharma [Age: 21 / M]\n"
                        "Consulting Physician: Dr. B. R. Kulkarni, MD\n"
                        "Institution / Clinic: Manipal Outpatient Clinic, Jayanagar\n"
                        "Provisional Diagnosis: Acute Febrile Illness with Bronchitis.\n"
                        "Advised strict bed rest: " + t2_obj.start_date.strftime('%d/%m/%Y') + " to " + t2_obj.end_date.strftime('%d/%m/%Y') + "\n"
                        "Medications: Paracetamol 650mg TDS, Azithromycin 500mg OD, [Unclear cough syrup dosage].\n"
                        "[Physician Signature & Official Rubber Stamp Detected]"
                    ),
                    human_verification_status=HumanVerificationStatus.VERIFIED,
                    verified_by=lec_user,
                    verified_at=timezone.now() - timedelta(hours=5),
                    verification_notes="Doctor signature and clinic seal validated against KMC registry. Bed rest duration matches absence dates.",
                    final_transcription_text="Verified medical certificate for acute bronchitis issued by Dr. B. R. Kulkarni, MD."
                )

                ts_pdf = generate_medical_transcription_pdf(doc1)
                doc1.transcription_pdf.save(ts_pdf.name, ts_pdf, save=True)
                doc1.transcription_pdf_generated_at = timezone.now() - timedelta(hours=5)
                doc1.save()

                MedicalAccessLog.objects.create(
                    document=doc1,
                    user=aarav_student.user,
                    action=MedicalAccessAction.VIEW_SCAN,
                    ip_address="192.168.1.101",
                    notes="Student uploaded prescription scan."
                )
                MedicalAccessLog.objects.create(
                    document=doc1,
                    user=lec_user,
                    action=MedicalAccessAction.VERIFY_DOCUMENT,
                    ip_address="192.168.1.50",
                    notes="Lecturer verified medical evidence via side-by-side interface."
                )

        # Doc 2: Chirag Reddy - Hospital Discharge Summary (MED-2026-00002)
        t4_obj = BenefitTicket.objects.filter(ticket_number="ATD-2026-00004").first()
        if t4_obj and chirag_student:
            doc2 = MedicalDocument.objects.filter(document_id="MED-2026-00002").first()
            if not doc2:
                pdf_doc2 = fitz.open()
                page2 = pdf_doc2.new_page(width=595, height=842)
                page2.insert_text((50, 72), "MANIPAL HOSPITAL — INPATIENT DISCHARGE SUMMARY", fontsize=14, fontname="helv")
                page2.insert_text((50, 100), "Department of General Surgery", fontsize=11, fontname="helv")
                page2.insert_text((50, 130), f"Admission Date: {t4_obj.start_date.strftime('%d/%m/%Y')}   Discharge Date: {t4_obj.end_date.strftime('%d/%m/%Y')}", fontsize=11, fontname="helv")
                page2.insert_text((50, 160), "Patient Name: Chirag Reddy   Age: 21   Sex: Male   IP No: IP-99214", fontsize=11, fontname="helv")
                page2.insert_text((50, 190), "Surgeon: Dr. Arvind Rao, MS (General Surgery)", fontsize=11, fontname="helv")
                page2.insert_text((50, 220), "Diagnosis: Acute Suppurative Appendicitis", fontsize=11, fontname="helv")
                page2.insert_text((50, 250), "Procedure: Emergency Laparoscopic Appendectomy (Uncomplicated)", fontsize=11, fontname="helv")
                page2.insert_text((50, 280), "Discharge Advice: 7 days post-operative recovery, avoid heavy physical exertion.", fontsize=11, fontname="helv")
                page2.insert_text((50, 340), "[Chief of Surgery Signature & Hospital Seal]", fontsize=10, fontname="helv")
                pdf_bytes2 = pdf_doc2.tobytes()
                pdf_doc2.close()

                doc2 = MedicalDocument.objects.create(
                    document_id="MED-2026-00002",
                    ticket=t4_obj,
                    student=chirag_student,
                    document_type=MedicalDocumentType.DISCHARGE_SUMMARY,
                    original_file=ContentFile(pdf_bytes2, name="chirag_appendectomy_discharge.pdf"),
                    original_filename="chirag_appendectomy_discharge.pdf",
                    file_hash=compute_file_hash(ContentFile(pdf_bytes2)),
                    file_size=len(pdf_bytes2),
                    version=1,
                    is_latest=True,
                    uploaded_by=chirag_student.user,
                    ocr_status=OCRProcessingStatus.COMPLETED,
                    ocr_provider="AttendSync Multimodal Handwriting AI",
                    ocr_confidence=94.5,
                    has_unclear_tokens=False,
                    ocr_processed_at=timezone.now() - timedelta(days=1),
                    patient_name="Chirag Reddy",
                    patient_name_confidence=98.0,
                    document_date=t4_obj.end_date,
                    doctor_name="Dr. Arvind Rao, MS",
                    doctor_name_confidence=95.0,
                    hospital_or_clinic="Manipal Hospital",
                    hospital_confidence=97.0,
                    diagnosis_wording="Acute Suppurative Appendicitis s/p Emergency Laparoscopic Appendectomy",
                    admission_date=t4_obj.start_date,
                    discharge_date=t4_obj.end_date,
                    signature_stamp_detected=True,
                    raw_extracted_text=(
                        "MANIPAL HOSPITAL — INPATIENT DISCHARGE SUMMARY\n"
                        "Department of General Surgery\n"
                        f"Admission Date: {t4_obj.start_date.strftime('%d/%m/%Y')}  Discharge Date: {t4_obj.end_date.strftime('%d/%m/%Y')}\n"
                        "Patient: Chirag Reddy (IP-99214)\n"
                        "Surgeon: Dr. Arvind Rao, MS (General Surgery)\n"
                        "Diagnosis: Acute Suppurative Appendicitis\n"
                        "Procedure: Emergency Laparoscopic Appendectomy\n"
                        "Discharge Advice: 7 days convalescence, avoid strenuous activity."
                    ),
                    human_verification_status=HumanVerificationStatus.IN_REVIEW,
                    verification_notes="Under review for emergency exception consideration by HOD.",
                )

                ts_pdf2 = generate_medical_transcription_pdf(doc2)
                doc2.transcription_pdf.save(ts_pdf2.name, ts_pdf2, save=True)
                doc2.transcription_pdf_generated_at = timezone.now() - timedelta(days=1)
                doc2.save()

                MedicalAccessLog.objects.create(
                    document=doc2,
                    user=chirag_student.user,
                    action=MedicalAccessAction.VIEW_SCAN,
                    ip_address="192.168.1.103",
                    notes="Student uploaded hospital discharge documentation."
                )

        # -------------------------------------------------------------
        # 12. Phase 7: Document Fraud Signals & Anti-Tampering Seeding
        # -------------------------------------------------------------
        self.stdout.write(self.style.NOTICE("Seeding Phase 7 Anti-Tampering & Official Certificates..."))

        # Issue official certificate for approved ticket ATD-2026-00001 (Aarav Sharma - SIH Finale)
        t1_cert = None
        t1_obj = BenefitTicket.objects.filter(ticket_number="ATD-2026-00001").first()
        if t1_obj and hod_user:
            existing_cert = OfficialAccreditationCertificate.objects.filter(ticket=t1_obj, is_latest=True).first()
            if not existing_cert:
                t1_cert = issue_official_certificate(
                    ticket=t1_obj,
                    hod_user=hod_user,
                    reason="Officially accredited following verified Smart India Hackathon participation roster."
                )

        # Seed Anomaly Report 1 (Simulated High-Priority Review on Ticket 3)
        t3_obj = BenefitTicket.objects.filter(ticket_number="ATD-2026-00003").first()
        if t3_obj:
            rep1 = DocumentAnomalyReport.objects.filter(report_id="ANM-2026-00001").first()
            if not rep1:
                rep1 = DocumentAnomalyReport.objects.create(
                    report_id="ANM-2026-00001",
                    ticket=t3_obj,
                    document_name="ieee_symposium_receipt.pdf",
                    document_source="Registration Voucher",
                    file_hash="e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
                    file_size=148290,
                    pdf_metadata={
                        'creator': 'Adobe Photoshop 24.1 (Windows)',
                        'producer': 'Adobe PDF Library 17.0',
                        'creation_date': 'D:20261125102000Z',
                        'modification_date': 'D:20261125101200Z',
                        'page_count': 1,
                        'font_count': 9,
                        'fonts': ['ArialMT', 'Helvetica-Bold', 'TimesNewRomanPSMT', 'MyriadPro-Regular', 'Calibri', 'CenturyGothic', 'CourierNewPSMT', 'Verdana', 'Tahoma'],
                        'image_count': 1
                    },
                    detected_signals=[
                        {
                            'type': 'SOFTWARE_EDIT_DETECTED',
                            'severity': AnomalySeverity.HIGH,
                            'title': 'Graphic Editing Tool Detected (Adobe Photoshop 24.1)',
                            'description': 'Document producer/creator indicates modification in graphic design software (Adobe Photoshop).',
                            'detail': 'Creator: "Adobe Photoshop 24.1 (Windows)" | Producer: "Adobe PDF Library 17.0"'
                        },
                        {
                            'type': 'METADATA_DATE_INCONSISTENCY',
                            'severity': AnomalySeverity.MEDIUM,
                            'title': 'Modification Date Precedes Creation Date',
                            'description': 'PDF timestamps are inverted; modification date is recorded earlier than creation date.',
                            'detail': 'Creation: 2026-11-25 10:20 | Modification: 2026-11-25 10:12'
                        },
                        {
                            'type': 'SUSPICIOUS_FONT_VARIETY',
                            'severity': AnomalySeverity.MEDIUM,
                            'title': 'Unusually High Font Diversity (9 font families)',
                            'description': 'A single-page official receipt exhibits 9 distinct embedded font families, suggesting cut-and-paste modifications.',
                            'detail': 'Embedded Fonts: ArialMT, Calibri, CenturyGothic, CourierNewPSMT, Helvetica-Bold...'
                        }
                    ],
                    status=RiskVerificationStatus.HIGH_PRIORITY_REVIEW,
                    critical_count=0,
                    high_count=1,
                    medium_count=2,
                    low_count=0,
                    human_outcome=HumanReviewOutcome.FLAGGED,
                    reviewed_by=lec_user,
                    reviewed_at=timezone.now() - timedelta(days=1),
                    review_notes="Photoshop metadata signature detected on IEEE receipt. Student requested to provide bank transaction confirmation."
                )

        # Seed Anomaly Report 2 (Clean scan on Ticket 2 - Aarav Bronchitis)
        t2_obj = BenefitTicket.objects.filter(ticket_number="ATD-2026-00002").first()
        if t2_obj:
            rep2 = DocumentAnomalyReport.objects.filter(report_id="ANM-2026-00002").first()
            if not rep2:
                rep2 = DocumentAnomalyReport.objects.create(
                    report_id="ANM-2026-00002",
                    ticket=t2_obj,
                    document_name="aarav_bronchitis_certificate.pdf",
                    document_source="Clinical Slip",
                    file_hash="7f83b1657ff1fc53b92dc18148a1d65dfc2d4b1fa3d677284addd200126d9069",
                    file_size=68240,
                    pdf_metadata={
                        'creator': 'Kyocera Document Solutions Scanner',
                        'producer': 'KDC Scanner Engine 3.2',
                        'creation_date': 'D:20261127091500Z',
                        'modification_date': 'D:20261127091500Z',
                        'page_count': 1,
                        'font_count': 1,
                        'fonts': ['Helvetica'],
                        'image_count': 1
                    },
                    detected_signals=[],
                    status=RiskVerificationStatus.VERIFIED_BY_HUMAN,
                    critical_count=0,
                    high_count=0,
                    medium_count=0,
                    low_count=0,
                    human_outcome=HumanReviewOutcome.CLEARED,
                    reviewed_by=lec_user,
                    reviewed_at=timezone.now() - timedelta(hours=4),
                    review_notes="Clean scanner metadata. Doctor stamp and registration number validated against Karnataka Medical Council records."
                )

        self.stdout.write(self.style.SUCCESS(
            "\nAttendSync Phase 7 Document Anti-Tampering & Accreditation Seeded Successfully!\n"
            "--------------------------------------------------\n"
            f"Department:          {dept.name} ({dept.code})\n"
            f"Accreditation Cert:  CERT-2026-00001 (Aarav Sharma - SIH Finale, Cryptographically Hashed PDF)\n"
            f"Verification QR:     Public tamper-proof QR code with masked student privacy\n"
            f"Anomaly Reports:     ANM-2026-00001 (Photoshop & Inverted Date Flagged for Staff Review)\n"
            f"                     ANM-2026-00002 (Clean Clinical Scan Human Verified & Cleared)\n"
            f"Audit Trails:        IntegrityAuditLog append-only immutable security ledger\n"
            "--------------------------------------------------"
        ))
