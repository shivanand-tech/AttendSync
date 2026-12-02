import os
import secrets
from django.core.management.base import BaseCommand, CommandError
from accounts.models import User, UserRole
from core.models import Department
from core.services import log_audit


class Command(BaseCommand):
    help = "Idempotently provision a UG Coordinator account for a department (default: CSE) without hardcoding passwords."

    def add_arguments(self, parser):
        parser.add_argument('--username', default='ug_coord_cse', help='Unique username for UG Coordinator')
        parser.add_argument('--department', default='CSE', help='Department code (default: CSE)')
        parser.add_argument('--full-name', default='UG Coordinator (CSE)', help='Display full name')
        parser.add_argument('--email', default='ugcoord.cse@college.edu', help='Institutional email')
        parser.add_argument('--faculty-id', default='FAC-UG-CSE-01', help='Unique Faculty ID')
        parser.add_argument('--password', default=None, help='Optional initial password; if omitted, uses UG_COORDINATOR_INIT_PASSWORD env var or generates a random temporary password')

    def handle(self, *args, **options):
        dept_code = options['department'].strip().upper()
        dept = Department.objects.filter(code=dept_code, is_active=True).first()
        if not dept:
            raise CommandError(f"Active department '{dept_code}' not found.")

        username = options['username'].strip()

        # Prevent duplicate UG Coordinator accounts for the same department or username
        existing = User.objects.filter(role=UserRole.UG_COORDINATOR, department=dept).first() or User.objects.filter(username=username).first()
        if existing:
            self.stdout.write(
                self.style.WARNING(
                    f"UG Coordinator account already exists: username='{existing.username}', role='{existing.role}', dept='{dept.code}'. No duplicate created."
                )
            )
            return

        raw_password = options['password'] or os.getenv('UG_COORDINATOR_INIT_PASSWORD')
        generated_temp = False
        if not raw_password:
            raw_password = f"Ug@{secrets.token_urlsafe(12)}"
            generated_temp = True

        user = User.objects.create_user(
            username=username,
            email=options['email'],
            password=raw_password,
            full_name=options['full_name'],
            role=UserRole.UG_COORDINATOR,
            department=dept,
            faculty_id=options['faculty_id'],
            is_active=True,
        )

        log_audit(
            action='UG_COORDINATOR_PROVISIONED',
            user=None,
            target_model='User',
            target_record_id=str(user.id),
            reason=f"Provisioned UG Coordinator account '{user.username}' for department {dept.code}.",
            metadata={'username': user.username, 'role': user.role, 'department': dept.code}
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Created UG Coordinator account: username='{user.username}', department='{dept.code}', role='{user.get_role_display()}'."
            )
        )
        if generated_temp:
            self.stdout.write(
                self.style.NOTICE(
                    f"Temporary one-time password generated: {raw_password} (Please change via Admin User Directory or password reset after first login.)"
                )
            )
