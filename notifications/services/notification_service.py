from django.utils import timezone
from django.contrib.auth import get_user_model
from notifications.models import (
    Notification,
    NotificationPreference,
    NotificationDeliveryLog,
    DeliveryChannel,
    DeliveryStatus,
    NotificationPriority,
    NotificationType,
)
from notifications.services.email_service import send_transactional_email

User = get_user_model()


def get_or_create_preferences(user) -> NotificationPreference:
    """Retrieves or initializes notification preferences for a user."""
    pref, _ = NotificationPreference.objects.get_or_create(user=user)
    return pref


def send_notification(
    user,
    title: str,
    message: str,
    notification_type: str = NotificationType.GENERAL,
    priority: str = NotificationPriority.NORMAL,
    related_model: str = "",
    related_id: str = "",
    target_url: str = "",
    send_email_if_eligible: bool = True
) -> Notification:
    """
    Central dispatcher for all AttendSync notifications.
    Creates in-app notification record, logs delivery channel, checks user preferences,
    and safely dispatches sanitized transactional email when configured.
    """
    # 1. Create in-app Notification record
    notification = Notification.objects.create(
        user=user,
        title=title,
        message=message,
        notification_type=notification_type,
        priority=priority,
        related_model=related_model,
        related_id=str(related_id),
        target_url=target_url,
    )

    # 2. Log in-app delivery
    NotificationDeliveryLog.objects.create(
        notification=notification,
        channel=DeliveryChannel.IN_APP,
        recipient_email=getattr(user, 'email', ''),
        status=DeliveryStatus.DELIVERED,
    )

    # 3. Handle transactional email if eligible
    pref = get_or_create_preferences(user)
    if send_email_if_eligible and pref.email_notifications_enabled and getattr(user, 'email', None):
        success, reason = send_transactional_email(
            recipient_email=user.email,
            subject=title,
            body=message,
            recipient_name=getattr(user, 'get_full_name', lambda: '')() or user.username
        )
        status = DeliveryStatus.DELIVERED if success else DeliveryStatus.SKIPPED
        NotificationDeliveryLog.objects.create(
            notification=notification,
            channel=DeliveryChannel.EMAIL,
            recipient_email=user.email,
            status=status,
            error_message="" if success else reason
        )

    return notification


def mark_notification_as_read(notification_id, user) -> bool:
    """Marks a single notification as read if belonging to user."""
    try:
        notif = Notification.objects.get(id=notification_id, user=user)
        notif.mark_as_read()
        return True
    except Notification.DoesNotExist:
        return False


def mark_all_notifications_as_read(user) -> int:
    """Marks all unread notifications for a user as read."""
    now = timezone.now()
    count = Notification.objects.filter(user=user, is_read=False).update(
        is_read=True,
        read_at=now
    )
    return count


def get_unread_notification_count(user) -> int:
    """Returns number of unread notifications for user."""
    if not user.is_authenticated:
        return 0
    return Notification.objects.filter(user=user, is_read=False).count()
