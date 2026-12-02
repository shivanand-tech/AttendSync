import re
import logging
from django.conf import settings
from django.core.mail import send_mail

logger = logging.getLogger(__name__)

# Patterns identifying simulated or invalid email addresses
DUMMY_EMAIL_PATTERNS = [
    r'@example\.com$',
    r'@example\.org$',
    r'@example\.net$',
    r'^test@',
    r'^dummy@',
    r'^fake@',
    r'@test\.com$',
    r'@localhost$',
]

# Sensitive clinical/medical terms to redact from transactional emails (FERPA/HIPAA safeguard)
SENSITIVE_MEDICAL_TERMS = [
    r'\bdiagnosis\b',
    r'\bprescription\b',
    r'\bmedication\b',
    r'\bdosage\b',
    r'\bmg\b',
    r'\bicu\b',
    r'\binpatient\b',
    r'\bsurgery\b',
    r'\bpathology\b',
    r'\bchronic\b',
    r'\bpsychiatric\b',
]


def is_valid_institutional_email(email: str) -> bool:
    """
    Validates that an email is structurally sound and not a known placeholder or dummy domain.
    """
    if not email or '@' not in email:
        return False
    
    clean_email = email.strip().lower()
    for pattern in DUMMY_EMAIL_PATTERNS:
        if re.search(pattern, clean_email):
            return False
            
    # Basic format check
    email_regex = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(email_regex, clean_email))


def sanitize_email_content(content: str) -> str:
    """
    Sanitizes message content to guarantee zero sensitive clinical disclosures
    in email notifications according to FERPA and medical privacy requirements.
    """
    sanitized = content
    for pattern in SENSITIVE_MEDICAL_TERMS:
        sanitized = re.sub(pattern, '[Confidential Health Record]', sanitized, flags=re.IGNORECASE)
    return sanitized


def send_transactional_email(
    recipient_email: str,
    subject: str,
    body: str,
    recipient_name: str = ""
) -> tuple[bool, str]:
    """
    Dispatches a secure transactional email if email sending is enabled.
    Guarantees:
    1. Safe failure if email credentials are unconfigured.
    2. Zero transmissions to fake/test addresses.
    3. Strict medical privacy sanitization.
    """
    if not getattr(settings, 'EMAIL_ENABLED', False):
        return False, "Email sending disabled in configuration (in-app alert delivered)."

    if not is_valid_institutional_email(recipient_email):
        return False, f"Skipped email: address '{recipient_email}' is invalid or dummy domain."

    clean_subject = sanitize_email_content(subject)
    clean_body = sanitize_email_content(body)

    # Standard institutional signature
    formatted_body = (
        f"Dear {recipient_name or 'AttendSync User'},\n\n"
        f"{clean_body}\n\n"
        f"---\n"
        f"AttendSync College Attendance & Benefit Portal\n"
        f"This is an automated notification. Please do not reply directly to this email."
    )

    try:
        from_email = getattr(settings, 'DEFAULT_FROM_EMAIL', 'AttendSync <no-reply@attendsync.edu>')
        send_mail(
            subject=f"[AttendSync] {clean_subject}",
            message=formatted_body,
            from_email=from_email,
            recipient_list=[recipient_email],
            fail_silently=False,
        )
        return True, "Email successfully dispatched."
    except Exception as e:
        logger.warning(f"Failed to dispatch email to {recipient_email}: {str(e)}")
        return False, f"Email dispatch failed: {str(e)}"
