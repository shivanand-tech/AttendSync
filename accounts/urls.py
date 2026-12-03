from django.urls import path
from . import views

app_name = 'accounts'

urlpatterns = [
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('account-status/', views.account_status_view, name='account_status'),
    path('users/', views.user_list_view, name='user_list'),
    path('users/create/', views.user_create_view, name='user_create'),
    path('users/<int:user_id>/edit/', views.user_edit_view, name='user_edit'),
    path('users/<int:user_id>/approve/', views.user_approve_view, name='user_approve'),
    path('users/<int:user_id>/reject/', views.user_reject_view, name='user_reject'),
    path('users/<int:user_id>/toggle-active/', views.user_toggle_active_view, name='user_toggle_active'),
    path('users/<int:user_id>/reset-password/', views.user_reset_password_view, name='user_reset_password'),
    path('audit-logs/', views.audit_log_list_view, name='audit_list'),
]

