from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import JsonResponse
from django.core.paginator import Paginator
from notifications.models import Notification, NotificationPreference
from notifications.services.notification_service import (
    mark_notification_as_read,
    mark_all_notifications_as_read,
    get_unread_notification_count,
    get_or_create_preferences,
)


@login_required
def notification_list_view(request):
    """
    Displays the user's notification center with read/unread filtering,
    priority indicators, and direct navigation links.
    """
    filter_mode = request.GET.get('filter', 'all')
    queryset = Notification.objects.filter(user=request.user)

    if filter_mode == 'unread':
        queryset = queryset.filter(is_read=False)
    elif filter_mode == 'urgent':
        queryset = queryset.filter(priority__in=['HIGH', 'URGENT'])

    paginator = Paginator(queryset, 20)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    unread_count = get_unread_notification_count(request.user)
    preferences = get_or_create_preferences(request.user)

    context = {
        'page_obj': page_obj,
        'unread_count': unread_count,
        'filter_mode': filter_mode,
        'preferences': preferences,
        'total_notifications': queryset.count(),
    }
    return render(request, 'notifications/notification_list.html', context)


@login_required
def mark_as_read_view(request, notification_id):
    """
    Marks a single notification as read and seamlessly navigates to the
    target object (e.g. ticket, review, or appeal) if target_url exists.
    """
    notification = get_object_or_404(Notification, id=notification_id, user=request.user)
    notification.mark_as_read()

    # If clicked with a direct target URL, redirect there immediately
    if notification.target_url:
        return redirect(notification.target_url)
    return redirect('notifications:list')


@login_required
def mark_all_read_view(request):
    """Marks all unread notifications for the user as read."""
    count = mark_all_notifications_as_read(request.user)
    messages.success(request, f"Marked {count} notifications as read.")
    return redirect('notifications:list')


@login_required
def unread_count_api_view(request):
    """JSON API endpoint returning live unread notification count for the navbar."""
    count = get_unread_notification_count(request.user)
    return JsonResponse({'unread_count': count})


@login_required
def notification_preferences_view(request):
    """Allows user to update their email and reminder alert preferences."""
    pref = get_or_create_preferences(request.user)

    if request.method == 'POST':
        pref.email_notifications_enabled = request.POST.get('email_notifications_enabled') == 'on'
        pref.deadline_reminders_enabled = request.POST.get('deadline_reminders_enabled') == 'on'
        pref.review_alerts_enabled = request.POST.get('review_alerts_enabled') == 'on'
        pref.save()
        messages.success(request, "Your notification preferences have been saved.")
        return redirect('notifications:list')

    return render(request, 'notifications/preferences.html', {'preferences': pref})
