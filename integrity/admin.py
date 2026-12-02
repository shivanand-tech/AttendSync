from django.contrib import admin
from .models import (
    DocumentAnomalyReport,
    OfficialAccreditationCertificate,
    IntegrityAuditLog,
)


@admin.register(DocumentAnomalyReport)
class DocumentAnomalyReportAdmin(admin.ModelAdmin):
    list_display = ('report_id', 'ticket', 'document_name', 'status', 'human_outcome', 'critical_count', 'high_count', 'created_at')
    list_filter = ('status', 'human_outcome', 'created_at')
    search_fields = ('report_id', 'ticket__ticket_number', 'ticket__student__usn', 'file_hash')
    readonly_fields = ('report_id', 'file_hash', 'file_size', 'created_at', 'updated_at')


@admin.register(OfficialAccreditationCertificate)
class OfficialAccreditationCertificateAdmin(admin.ModelAdmin):
    list_display = ('certificate_id', 'student', 'department', 'version', 'status', 'is_latest', 'sha256_hash', 'issue_timestamp')
    list_filter = ('status', 'is_latest', 'department', 'issue_timestamp')
    search_fields = ('certificate_id', 'student__usn', 'verification_code', 'sha256_hash')
    readonly_fields = ('certificate_id', 'verification_code', 'sha256_hash', 'issue_timestamp', 'created_at', 'updated_at')


@admin.register(IntegrityAuditLog)
class IntegrityAuditLogAdmin(admin.ModelAdmin):
    list_display = ('timestamp', 'actor', 'action', 'target_model', 'target_id', 'ip_address')
    list_filter = ('action', 'target_model', 'timestamp')
    search_fields = ('target_id', 'action', 'actor__username', 'actor__full_name', 'ip_address')
    readonly_fields = ('timestamp', 'actor', 'action', 'target_model', 'target_id', 'reason', 'ip_address', 'user_agent', 'details')

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False
