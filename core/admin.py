from django.contrib import admin
from .models import AuditLog, Department


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ('name', 'code', 'is_active', 'created_at')
    search_fields = ('name', 'code')
    list_filter = ('is_active',)


@admin.register(AuditLog)
class AuditLogAdmin(admin.ModelAdmin):
    list_display = ('timestamp', 'user', 'action', 'target_model', 'target_record_id', 'ip_address')
    list_filter = ('action', 'target_model', 'timestamp')
    search_fields = ('user__username', 'action', 'reason', 'ip_address')
    readonly_fields = ('timestamp', 'user', 'action', 'target_model', 'target_record_id', 'ip_address', 'reason', 'metadata')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
