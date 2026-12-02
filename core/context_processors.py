from django.conf import settings


def app_info(request):
    """Global template context processor for AttendSync branding & metadata."""
    return {
        'APP_NAME': 'AttendSync',
        'APP_SUBTITLE': 'College Attendance & Benefit Management Portal',
        'APP_VERSION': 'v1.0 (Phase 1)',
        'CURRENT_USER': request.user if hasattr(request, 'user') and request.user.is_authenticated else None,
    }

