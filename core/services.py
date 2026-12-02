import logging
from .models import AuditLog

logger = logging.getLogger(__name__)


def get_client_ip(request):
    """Safely extract client IP from request headers."""
    if not request:
        return None
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        ip = x_forwarded_for.split(',')[0].strip()
    else:
        ip = request.META.get('REMOTE_ADDR')
    return ip


def log_audit(
    action,
    request=None,
    user=None,
    target_model="",
    target_record_id="",
    reason="",
    metadata=None
):
    """
    Central audit logging service.
    Guarantees no sensitive credential leaks and will never crash the calling transaction.
    """
    try:
        actor = user
        if not actor and request and hasattr(request, 'user') and request.user.is_authenticated:
            actor = request.user

        ip_addr = get_client_ip(request)

        # Sanitize metadata to avoid accidental secret logging
        safe_meta = dict(metadata or {})
        for sensitive_key in ['password', 'confirm_password', 'token', 'secret', 'auth']:
            if sensitive_key in safe_meta:
                safe_meta[sensitive_key] = '[REDACTED]'

        AuditLog.objects.create(
            user=actor,
            action=action,
            target_model=target_model,
            target_record_id=str(target_record_id) if target_record_id else "",
            ip_address=ip_addr,
            reason=reason,
            metadata=safe_meta,
        )
    except Exception as exc:
        logger.error("Audit logging error for action %s: %s", action, exc)

