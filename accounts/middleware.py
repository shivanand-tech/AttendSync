from django.contrib import messages
from django.contrib.auth import logout
from django.shortcuts import redirect
from django.urls import reverse

from .models import AccountApprovalStatus


class AccountAuthorizationMiddleware:
    """
    Ensures authenticated users are active, approved, and not suspended/disabled
    before accessing any protected portal route.
    """
    EXEMPT_PREFIXES = ('/static/', '/media/', '/auth/login/', '/auth/logout/', '/auth/account-status/', '/health/')

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user and user.is_authenticated:
            path = request.path
            if not any(path.startswith(prefix) for prefix in self.EXEMPT_PREFIXES):
                if not user.is_authorized_for_portal:
                    status_code = user.approval_status
                    reason = user.rejection_reason
                    logout(request)
                    if status_code == AccountApprovalStatus.PENDING:
                        messages.warning(
                            request,
                            "Your account is awaiting authorization from the college administration."
                        )
                    elif status_code == AccountApprovalStatus.REJECTED:
                        msg = "Your account authorization request was rejected. Please contact the college administration."
                        if reason:
                            msg = f"{msg} Reason: {reason}"
                        messages.error(request, msg)
                    else:
                        messages.error(
                            request,
                            "Your account has been disabled or deactivated. Please contact your college administrator."
                        )
                    return redirect(f"{reverse('accounts:account_status')}?status={status_code}")

        return self.get_response(request)
