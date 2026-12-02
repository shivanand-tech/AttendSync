from django.db import models
from django.conf import settings


class Department(models.Model):
    """
    Academic Department (e.g., Computer Science & Engineering).
    Designed to support pilot single-department first, then multi-department scaling.
    """
    name = models.CharField(max_length=120, unique=True)
    code = models.CharField(max_length=20, unique=True, help_text="Short uppercase code, e.g. CSE")
    description = models.TextField(blank=True, default="")
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']
        verbose_name = 'Department'
        verbose_name_plural = 'Departments'

    def clean(self):
        if self.code:
            self.code = self.code.strip().upper()

    def save(self, *args, **kwargs):
        self.clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.code})"


class AuditLog(models.Model):
    """
    Centralized, tamper-evident audit trail for all significant system actions.
    Never stores sensitive passwords, auth tokens, or private medical details.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='audit_logs'
    )
    action = models.CharField(
        max_length=100,
        db_index=True,
        help_text="Standard action token, e.g., USER_LOGIN, USER_CREATED, ROLE_CHANGED"
    )
    target_model = models.CharField(max_length=100, blank=True, default="")
    target_record_id = models.CharField(max_length=100, blank=True, default="")
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    reason = models.TextField(blank=True, default="")
    metadata = models.JSONField(
        default=dict,
        blank=True,
        help_text="Sanitized contextual metadata before/after changes"
    )
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-timestamp']
        verbose_name = 'Audit Log'
        verbose_name_plural = 'Audit Logs'

    def delete(self, *args, **kwargs):
        raise PermissionError("AuditLog records are immutable and append-only. Deletion is strictly prohibited.")

    def save(self, *args, **kwargs):
        if self.pk and not kwargs.get('force_insert', False):
            if AuditLog.objects.filter(pk=self.pk).exists():
                raise PermissionError("AuditLog records are immutable. Modification is strictly prohibited.")
        super().save(*args, **kwargs)

    def __str__(self):
        actor = self.user.username if self.user else "System/Anonymous"
        return f"[{self.timestamp:%Y-%m-%d %H:%M:%S}] {actor} -> {self.action}"
