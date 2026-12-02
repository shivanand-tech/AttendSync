from django.contrib import admin
from .models import MedicalDocument, MedicalAccessLog


@admin.register(MedicalDocument)
class MedicalDocumentAdmin(admin.ModelAdmin):
    list_display = (
        'document_id', 'student', 'ticket', 'document_type',
        'version', 'is_latest', 'ocr_status', 'ocr_confidence',
        'human_verification_status', 'created_at'
    )
    list_filter = ('document_type', 'ocr_status', 'human_verification_status', 'is_latest')
    search_fields = ('document_id', 'student__usn', 'student__user__full_name', 'doctor_name', 'hospital_or_clinic')
    readonly_fields = ('document_id', 'file_hash', 'file_size', 'created_at', 'updated_at')


@admin.register(MedicalAccessLog)
class MedicalAccessLogAdmin(admin.ModelAdmin):
    list_display = ('timestamp', 'document', 'user', 'action', 'ip_address')
    list_filter = ('action', 'timestamp')
    search_fields = ('document__document_id', 'user__username', 'user__full_name', 'ip_address')
    readonly_fields = ('timestamp',)
