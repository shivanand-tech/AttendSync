from functools import wraps
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from .models import AccountApprovalStatus, UserRole


HOD_EQUIVALENT_ROLES = (UserRole.HOD, UserRole.UG_COORDINATOR)


def is_hod_equivalent(user) -> bool:
    """Returns True if user holds HOD or HOD-equivalent (UG Coordinator) authority."""
    return bool(user and user.is_authenticated and getattr(user, 'role', None) in HOD_EQUIVALENT_ROLES)


def get_dashboard_url_for_user(user):
    """
    Returns the designated dashboard URL route for an authenticated user role.
    """
    if not user or not user.is_authenticated:
        return reverse('accounts:login')

    if not user.is_authorized_for_portal:
        return f"{reverse('accounts:account_status')}?status={user.approval_status}"

    role_dashboards = {
        UserRole.STUDENT: 'core:student_dashboard',
        UserRole.LECTURER: 'core:lecturer_dashboard',
        UserRole.EVENT_COORDINATOR: 'core:coordinator_dashboard',
        UserRole.HOD: 'core:hod_dashboard',
        UserRole.UG_COORDINATOR: 'core:hod_dashboard',
        UserRole.ADMIN: 'core:admin_dashboard',
    }
    return reverse(role_dashboards.get(user.role, 'core:student_dashboard'))


def role_required(*allowed_roles):
    """
    Strict decorator for view functions that restricts access to specified roles.
    Raises PermissionDenied (403) for authenticated users lacking the required role.
    Redirects unauthenticated users to the login page.
    """
    def decorator(view_func):
        @wraps(view_func)
        def _wrapped_view(request, *args, **kwargs):
            if not request.user.is_authenticated:
                return redirect(f"{reverse('accounts:login')}?next={request.path}")

            if not request.user.is_active:
                raise PermissionDenied("Account is inactive.")

            if request.user.approval_status == AccountApprovalStatus.PENDING:
                raise PermissionDenied("Your account is awaiting authorization from the college administration.")

            if request.user.approval_status == AccountApprovalStatus.REJECTED:
                raise PermissionDenied("Your account authorization request was rejected.")

            if not request.user.is_authorized_for_portal:
                raise PermissionDenied("Your account is currently disabled or suspended.")

            # Superusers always have admin access
            user_role = request.user.role
            if request.user.is_superuser and UserRole.ADMIN in allowed_roles:
                return view_func(request, *args, **kwargs)

            if user_role not in allowed_roles:
                raise PermissionDenied(
                    f"Access Denied: Your role ({request.user.get_role_display()}) "
                    f"is not authorized for this resource."
                )

            return view_func(request, *args, **kwargs)
        return _wrapped_view
    return decorator


class RoleRequiredMixin:
    """
    Mixin for Class-Based Views to enforce strict role-based authorization.
    """
    allowed_roles = ()

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect(f"{reverse('accounts:login')}?next={request.path}")

        if not request.user.is_active:
            raise PermissionDenied("Account is inactive.")

        if request.user.approval_status == AccountApprovalStatus.PENDING:
            raise PermissionDenied("Your account is awaiting authorization from the college administration.")

        if request.user.approval_status == AccountApprovalStatus.REJECTED:
            raise PermissionDenied("Your account authorization request was rejected.")

        if not request.user.is_authorized_for_portal:
            raise PermissionDenied("Your account is currently disabled or suspended.")

        if request.user.is_superuser and UserRole.ADMIN in self.allowed_roles:
            return super().dispatch(request, *args, **kwargs)

        if request.user.role not in self.allowed_roles:
            raise PermissionDenied(
                f"Access Denied: Your role ({request.user.get_role_display()}) "
                f"is not authorized for this resource."
            )

        return super().dispatch(request, *args, **kwargs)


# Convenience decorators
student_required = role_required(UserRole.STUDENT)
lecturer_required = role_required(UserRole.LECTURER)
coordinator_required = role_required(UserRole.EVENT_COORDINATOR)
hod_required = role_required(*HOD_EQUIVALENT_ROLES)
admin_required = role_required(UserRole.ADMIN)
faculty_required = role_required(UserRole.LECTURER, *HOD_EQUIVALENT_ROLES)

