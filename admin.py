from django.contrib import admin

from core.models import (
    Cluster,
    DBInstance,
    Department,
    InstanceDailyStat,
    PasswordRotationLog,
    RequestTimingLog,
)


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "owner", "created_at")
    search_fields = ("code", "name")


@admin.register(Cluster)
class ClusterAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "department", "engine", "region")
    list_filter = ("engine", "department")
    search_fields = ("code", "name")


@admin.register(DBInstance)
class DBInstanceAdmin(admin.ModelAdmin):
    list_display = ("name", "host", "port", "cluster", "role", "status", "password_rotated_at")
    list_filter = ("status", "role", "cluster__department")
    search_fields = ("name", "host")
    # 密码字段不在后台展示，避免明文进入页面和浏览器历史
    exclude = ("password",)
    readonly_fields = ("password_rotated_at", "last_probe_at", "last_probe_ok")


@admin.register(PasswordRotationLog)
class PasswordRotationLogAdmin(admin.ModelAdmin):
    list_display = ("instance", "rotated_at", "trigger", "success", "message")
    list_filter = ("trigger", "success")
    readonly_fields = [f.name for f in PasswordRotationLog._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(InstanceDailyStat)
class InstanceDailyStatAdmin(admin.ModelAdmin):
    list_display = ("stat_date", "department", "cluster", "instance_count")
    list_filter = ("stat_date", "department")
    readonly_fields = [f.name for f in InstanceDailyStat._meta.fields]

    def has_add_permission(self, request):
        return False


@admin.register(RequestTimingLog)
class RequestTimingLogAdmin(admin.ModelAdmin):
    list_display = ("created_at", "method", "path", "status_code", "duration_ms")
    list_filter = ("method", "status_code")
    readonly_fields = [f.name for f in RequestTimingLog._meta.fields]

    def has_add_permission(self, request):
        return False
