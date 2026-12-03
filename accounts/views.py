from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.core.paginator import Paginator
from django.db.models import Q
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme

from core.models import AuditLog, Department
from core.services import get_client_ip, log_audit
from .forms import AdminPasswordResetForm, LoginForm, UserCreationForm, UserEditForm
from .models import AccountApprovalStatus, User, UserRole
from .permissions import admin_required, get_dashboard_url_for_user
from .rate_limit import clear_failed_attempts, is_rate_limited, record_failed_attempt


def login_view(request):
    """
    Unified, secure login view for all college roles.
    Features rate limiting, non-revealing error messages, and role-based routing.
    """
    if request.user.is_authenticated:
        return redirect(get_dashboard_url_for_user(request.user))

    client_ip = get_client_ip(request)
    form = LoginForm(request.POST or None)

    if request.method == 'POST':
        if form.is_valid():
            username = form.cleaned_data['username'].strip()
            password = form.cleaned_data['password']
            remember_me = form.cleaned_data.get('remember_me', False)

            # Check rate limiting / brute-force lockout
            limited, wait_seconds = is_rate_limited(username, client_ip)
            if limited:
                wait_mins = max(1, (wait_seconds + 59) // 60)
                messages.error(
                    request,
                    f"Too many failed login attempts. For security, your access is temporarily locked. "
                    f"Please try again in {wait_mins} minute(s) or contact your administrator."
                )
                log_audit(
                    action='LOGIN_RATE_LIMITED',
                    request=request,
                    reason=f"Exceeded failure threshold for username: {username}",
                    metadata={'attempted_username': username, 'ip': client_ip}
                )
                return render(request, 'auth/login.html', {'form': form})

            # First attempt direct authentication via Django's backend
            user = authenticate(request, username=username, password=password)

            # If username was entered as USN or Faculty ID, allow lookup
            if user is None:
                alt_user = (
                    User.objects.filter(Q(usn__iexact=username) | Q(faculty_id__iexact=username)).first()
                )
                if alt_user and alt_user.check_password(password) and alt_user.is_active:
                    user = alt_user

            # If user is still None, check if this is an inactive account with correct password
            if user is None:
                candidate = (
                    User.objects.filter(
                        Q(username__iexact=username) | Q(usn__iexact=username) | Q(faculty_id__iexact=username)
                    ).first()
                )
                if candidate and candidate.check_password(password) and not candidate.is_active:
                    log_audit(
                        action='LOGIN_INACTIVE_ATTEMPT',
                        request=request,
                        user=candidate,
                        reason="Attempted login on deactivated account",
                        metadata={'username': username}
                    )
                    messages.error(
                        request,
                        "Your account has been deactivated. Please contact your college administrator."
                    )
                    return render(request, 'auth/login.html', {'form': form})

            if user is not None:
                if not user.is_active:
                    log_audit(
                        action='LOGIN_INACTIVE_ATTEMPT',
                        request=request,
                        user=user,
                        reason="Attempted login on deactivated account",
                        metadata={'username': username}
                    )
                    messages.error(
                        request,
                        "Your account has been deactivated. Please contact your college administrator."
                    )
                    return render(request, 'auth/account_status.html', {
                        'status': 'DISABLED',
                        'status_title': 'Account Deactivated',
                        'status_message': 'Your account has been deactivated or disabled. Please contact your college administrator.',
                    })

                if user.approval_status == AccountApprovalStatus.PENDING:
                    log_audit(
                        action='LOGIN_PENDING_ATTEMPT',
                        request=request,
                        user=user,
                        reason="Attempted login before account authorization",
                        metadata={'username': username, 'role': user.role}
                    )
                    messages.warning(
                        request,
                        "Your account is awaiting authorization from the college administration."
                    )
                    return render(request, 'auth/account_status.html', {
                        'status': 'PENDING',
                        'status_title': 'Account Pending Authorization',
                        'status_message': 'Your account is awaiting authorization from the college administration.',
                    })

                if user.approval_status == AccountApprovalStatus.REJECTED:
                    log_audit(
                        action='LOGIN_REJECTED_ATTEMPT',
                        request=request,
                        user=user,
                        reason="Attempted login on rejected account",
                        metadata={'username': username, 'role': user.role}
                    )
                    msg = "Your account authorization request was rejected. Please contact the college administration."
                    if user.rejection_reason:
                        msg = f"{msg} Reason: {user.rejection_reason}"
                    messages.error(request, msg)
                    return render(request, 'auth/account_status.html', {
                        'status': 'REJECTED',
                        'status_title': 'Account Authorization Rejected',
                        'status_message': msg,
                    })

                if not user.is_authorized_for_portal:
                    log_audit(
                        action='LOGIN_INACTIVE_ATTEMPT',
                        request=request,
                        user=user,
                        reason="Attempted login on suspended or inactive student profile",
                        metadata={'username': username, 'role': user.role}
                    )
                    messages.error(
                        request,
                        "Your student enrollment or portal access is currently suspended. Please contact the academic office."
                    )
                    return render(request, 'auth/account_status.html', {
                        'status': 'DISABLED',
                        'status_title': 'Portal Access Suspended',
                        'status_message': 'Your student enrollment or portal access is currently suspended. Please contact the academic office.',
                    })

                # Successful authentication
                clear_failed_attempts(username, client_ip)
                login(request, user)

                # Remember Me handling
                if remember_me:
                    request.session.set_expiry(86400 * 30)  # 30 days
                else:
                    request.session.set_expiry(0)  # Browser session only

                log_audit(
                    action='USER_LOGIN',
                    request=request,
                    user=user,
                    reason="Successful authentication",
                    metadata={'role': user.role, 'ip': client_ip}
                )

                messages.success(request, f"Welcome back, {user.display_name}!")

                # Safe redirect verification
                next_url = request.GET.get('next')
                if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                    return redirect(next_url)

                return redirect(get_dashboard_url_for_user(user))

            else:
                # Failed login: record attempt & log generic error
                record_failed_attempt(username, client_ip)
                log_audit(
                    action='USER_LOGIN_FAILED',
                    request=request,
                    reason="Invalid credentials supplied",
                    metadata={'attempted_username': username, 'ip': client_ip}
                )
                # Generic message: never reveal whether username exists
                messages.error(
                    request,
                    "Invalid credentials. Please verify your username and password, or contact an administrator."
                )

    return render(request, 'auth/login.html', {'form': form})


def account_status_view(request):
    """
    Displays a clear status page for accounts awaiting authorization, rejected, or disabled.
    """
    status_param = request.GET.get('status', 'PENDING').upper()
    if status_param == AccountApprovalStatus.REJECTED:
        ctx = {
            'status': 'REJECTED',
            'status_title': 'Account Authorization Rejected',
            'status_message': 'Your account authorization request was rejected. Please contact the college administration.',
        }
    elif status_param in ('DISABLED', 'INACTIVE'):
        ctx = {
            'status': 'DISABLED',
            'status_title': 'Account Disabled',
            'status_message': 'Your account has been disabled or deactivated. Please contact your college administrator.',
        }
    else:
        ctx = {
            'status': 'PENDING',
            'status_title': 'Account Pending Authorization',
            'status_message': 'Your account is awaiting authorization from the college administration.',
        }
    return render(request, 'auth/account_status.html', ctx)


def logout_view(request):
    """
    Secure logout view terminating the active session.
    """
    if request.user.is_authenticated:
        user = request.user
        log_audit(
            action='USER_LOGOUT',
            request=request,
            user=user,
            reason="User initiated logout"
        )
        logout(request)
        messages.info(request, "You have been logged out securely.")
    return redirect('accounts:login')


@admin_required
def user_list_view(request):
    """
    Admin user management list with search, role filters, and pagination.
    """
    search_query = request.GET.get('q', '').strip()
    role_filter = request.GET.get('role', '').strip()
    status_filter = request.GET.get('status', '').strip()
    dept_filter = request.GET.get('department', '').strip()
    approval_filter = request.GET.get('approval', '').strip()

    users = User.objects.select_related('department').all().order_by('-created_at')

    if search_query:
        users = users.filter(
            Q(username__icontains=search_query) |
            Q(full_name__icontains=search_query) |
            Q(usn__icontains=search_query) |
            Q(faculty_id__icontains=search_query) |
            Q(email__icontains=search_query)
        )

    if role_filter:
        users = users.filter(role=role_filter)

    if status_filter:
        if status_filter == 'active':
            users = users.filter(is_active=True)
        elif status_filter == 'inactive':
            users = users.filter(is_active=False)

    if approval_filter:
        users = users.filter(approval_status=approval_filter)

    if dept_filter:
        users = users.filter(department_id=dept_filter)

    paginator = Paginator(users, 15)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    departments = Department.objects.filter(is_active=True)
    roles = UserRole.choices

    return render(request, 'accounts/user_list.html', {
        'page_obj': page_obj,
        'departments': departments,
        'roles': roles,
        'approval_choices': AccountApprovalStatus.choices,
        'search_query': search_query,
        'selected_role': role_filter,
        'selected_status': status_filter,
        'selected_dept': dept_filter,
        'selected_approval': approval_filter,
        'total_count': paginator.count,
    })


@admin_required
def user_create_view(request):
    """
    Admin view for registering a new student, lecturer, coordinator, HOD, or admin.
    """
    if request.method == 'POST':
        form = UserCreationForm(request.POST)
        if form.is_valid():
            user = form.save()
            log_audit(
                action='USER_CREATED',
                request=request,
                target_model='User',
                target_record_id=str(user.id),
                reason=f"Created user {user.username} with role {user.role}",
                metadata={'created_username': user.username, 'role': user.role}
            )
            messages.success(request, f"User '{user.username}' created successfully.")
            return redirect('accounts:user_list')

    else:
        form = UserCreationForm()

    return render(request, 'accounts/user_create.html', {'form': form})


@admin_required
def user_edit_view(request, user_id):
    """
    Admin view to edit user account details.
    """
    target_user = get_object_or_404(User, pk=user_id)
    is_self = (request.user.id == target_user.id)

    if request.method == 'POST':
        form = UserEditForm(request.POST, instance=target_user)
        if form.is_valid():
            updated_user = form.save(commit=False)
            # Guardrail: Prevent admin from deactivating or demoting themselves
            if is_self:
                if not updated_user.is_active:
                    messages.error(request, "You cannot deactivate your own administrative account.")
                    return render(request, 'accounts/user_edit.html', {'form': form, 'target_user': target_user, 'is_self': is_self})
                if updated_user.role != UserRole.ADMIN:
                    messages.error(request, "You cannot remove administrator privileges from your own account.")
                    return render(request, 'accounts/user_edit.html', {'form': form, 'target_user': target_user, 'is_self': is_self})

            updated_user.save()
            log_audit(
                action='USER_UPDATED',
                request=request,
                target_model='User',
                target_record_id=str(target_user.id),
                reason=f"Updated account info for {target_user.username}",
                metadata={'username': target_user.username, 'new_role': updated_user.role}
            )
            messages.success(request, f"User '{target_user.username}' updated successfully.")
            return redirect('accounts:user_list')

    else:
        form = UserEditForm(instance=target_user)

    return render(request, 'accounts/user_edit.html', {
        'form': form,
        'target_user': target_user,
        'is_self': is_self,
    })


@admin_required
def user_toggle_active_view(request, user_id):
    """
    Toggle activation status of a user account.
    """
    if request.method == 'POST':
        target_user = get_object_or_404(User, pk=user_id)
        if target_user.id == request.user.id:
            messages.error(request, "Security protection: You cannot deactivate your own account.")
            return redirect('accounts:user_list')


        target_user.is_active = not target_user.is_active
        target_user.save()

        action_name = 'USER_ACTIVATED' if target_user.is_active else 'USER_DEACTIVATED'
        status_text = "activated" if target_user.is_active else "deactivated"

        log_audit(
            action=action_name,
            request=request,
            target_model='User',
            target_record_id=str(target_user.id),
            reason=f"Admin {status_text} user {target_user.username}",
            metadata={'username': target_user.username, 'is_active': target_user.is_active}
        )
        messages.success(request, f"User '{target_user.username}' has been {status_text}.")

    return redirect('accounts:user_list')



@admin_required
def user_reset_password_view(request, user_id):
    """
    Admin workflow to reset user password.
    """
    target_user = get_object_or_404(User, pk=user_id)

    if request.method == 'POST':
        form = AdminPasswordResetForm(request.POST)
        if form.is_valid():
            new_password = form.cleaned_data['new_password']
            target_user.set_password(new_password)
            target_user.save()

            log_audit(
                action='PASSWORD_RESET',
                request=request,
                target_model='User',
                target_record_id=str(target_user.id),
                reason=f"Administrator reset password for user {target_user.username}",
                metadata={'target_username': target_user.username}
            )
            messages.success(request, f"Password for '{target_user.username}' has been reset successfully.")
            return redirect('accounts:user_list')

    else:
        form = AdminPasswordResetForm()

    return render(request, 'accounts/password_reset.html', {
        'form': form,
        'target_user': target_user,
    })


@admin_required
def audit_log_list_view(request):
    """
    View system audit trail logs.
    """
    action_filter = request.GET.get('action', '').strip()
    search_query = request.GET.get('q', '').strip()

    logs = AuditLog.objects.select_related('user').all()

    if action_filter:
        logs = logs.filter(action=action_filter)

    if search_query:
        logs = logs.filter(
            Q(user__username__icontains=search_query) |
            Q(reason__icontains=search_query) |
            Q(ip_address__icontains=search_query) |
            Q(target_model__icontains=search_query)
        )

    paginator = Paginator(logs, 20)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    distinct_actions = AuditLog.objects.values_list('action', flat=True).distinct()

    return render(request, 'accounts/audit_list.html', {
        'page_obj': page_obj,
        'actions': distinct_actions,
        'selected_action': action_filter,
        'search_query': search_query,
        'total_count': paginator.count,
    })


@admin_required
def user_approve_view(request, user_id):
    """
    Authorize a pending or rejected user account.
    """
    if request.method == 'POST':
        target_user = get_object_or_404(User, pk=user_id)
        if target_user.id == request.user.id:
            messages.error(request, "You cannot modify the authorization status of your own account.")
            return redirect('accounts:user_list')

        target_user.approval_status = AccountApprovalStatus.APPROVED
        target_user.is_active = True
        target_user.approved_by = request.user
        target_user.approved_at = timezone.now()
        target_user.rejection_reason = ""
        target_user.save()

        profile = getattr(target_user, 'student_profile', None)
        if profile is not None and not profile.is_active:
            profile.is_active = True
            profile.save(update_fields=['is_active'])

        log_audit(
            action='USER_APPROVED',
            request=request,
            target_model='User',
            target_record_id=str(target_user.id),
            reason=f"Authorized user account {target_user.username}",
            metadata={'username': target_user.username, 'role': target_user.role}
        )
        messages.success(request, f"User '{target_user.username}' has been authorized.")
    return redirect('accounts:user_list')


@admin_required
def user_reject_view(request, user_id):
    """
    Reject a user account authorization request.
    """
    if request.method == 'POST':
        target_user = get_object_or_404(User, pk=user_id)
        if target_user.id == request.user.id:
            messages.error(request, "You cannot reject your own administrative account.")
            return redirect('accounts:user_list')

        reason = request.POST.get('rejection_reason', '').strip()[:255]
        target_user.approval_status = AccountApprovalStatus.REJECTED
        target_user.is_active = False
        target_user.rejection_reason = reason or "Rejected by system administrator."
        target_user.save()

        profile = getattr(target_user, 'student_profile', None)
        if profile is not None and profile.is_active:
            profile.is_active = False
            profile.save(update_fields=['is_active'])

        log_audit(
            action='USER_REJECTED',
            request=request,
            target_model='User',
            target_record_id=str(target_user.id),
            reason=f"Rejected user account {target_user.username}: {target_user.rejection_reason}",
            metadata={'username': target_user.username, 'role': target_user.role}
        )
        messages.warning(request, f"User '{target_user.username}' authorization has been rejected.")
    return redirect('accounts:user_list')
