from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin
from .models import User


@admin.register(User)
class UserAdmin(BaseUserAdmin):
    list_display = ('username', 'full_name', 'role', 'department', 'usn', 'faculty_id', 'is_active', 'is_staff')
    list_filter = ('role', 'is_active', 'department')
    search_fields = ('username', 'full_name', 'email', 'usn', 'faculty_id')
    ordering = ('username',)

    fieldsets = BaseUserAdmin.fieldsets + (
        ('AttendSync Profile', {
            'fields': ('full_name', 'role', 'department', 'usn', 'faculty_id')
        }),
    )

    add_fieldsets = BaseUserAdmin.add_fieldsets + (
        ('AttendSync Profile', {
            'fields': ('full_name', 'role', 'department', 'usn', 'faculty_id')
        }),
    )
