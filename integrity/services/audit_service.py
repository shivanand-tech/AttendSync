import logging
from django.utils import timezone
from integrity.models import IntegrityAuditLog

logger = logging.getLogger(__name__)


def log_integrity_audit(
    action: str,
    target_model: str,
    target_id: str,
    actor=None,
    reason: str = "",
    ip_address: str = None,
    user_agent: str = "",
    details: dict = None
) -> IntegrityAuditLog:
    """
    Appends an immutable, tamper-evident audit record for anti-tamper and integrity actions.
    Guaranteed not to crash caller transactions.
    """
    details = details or {}
    try:
        user_obj = actor if getattr(actor, 'is_authenticated', False) else None
        return IntegrityAuditLog.objects.create(
            actor=user_obj,
            action=action,
            target_model=target_model,
            target_id=str(target_id),
            reason=reason[:1000] if reason else "",
            ip_address=ip_address,
            user_agent=user_agent[:255] if user_agent else "",
            details=details
        )
    except Exception as e:
        logger.error(f"Failed to record IntegrityAuditLog: {e}")
        return None
