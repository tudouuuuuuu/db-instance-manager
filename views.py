"""接口层：三组 CRUD + 探测 / 轮换 / 统计触发。"""
from __future__ import annotations

from django.db.models import ProtectedError
from django.utils import timezone
from django.utils.timezone import localtime
from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response

from core.models import Cluster, DBInstance, Department, InstanceDailyStat, PasswordRotationLog
from core.serializers import (
    ClusterSerializer,
    DBInstanceSerializer,
    DepartmentSerializer,
    InstanceDailyStatSerializer,
    PasswordRotationLogSerializer,
)
from core.services import generate_password, probe_tcp
from core.tasks import aggregate_daily_instance_stats


class ProtectedDeleteMixin:
    """外键被引用时，把数据库层的 ProtectedError 翻译成可读的 409。"""

    protected_message = "该记录仍被下级数据引用，无法删除"

    def destroy(self, request, *args, **kwargs):
        try:
            return super().destroy(request, *args, **kwargs)
        except ProtectedError:
            return Response({"detail": self.protected_message}, status=status.HTTP_409_CONFLICT)


class DepartmentViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    queryset = Department.objects.all()
    serializer_class = DepartmentSerializer
    search_fields = ["name", "code", "owner"]
    ordering_fields = ["code", "created_at"]
    protected_message = "部门下仍有集群，请先迁移或删除集群"


class ClusterViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    queryset = Cluster.objects.select_related("department").all()
    serializer_class = ClusterSerializer
    search_fields = ["name", "code", "region"]
    ordering_fields = ["code", "created_at"]
    filterset_fields = ["department", "engine"]
    protected_message = "集群下仍有实例，请先迁移或删除实例"


class DBInstanceViewSet(ProtectedDeleteMixin, viewsets.ModelViewSet):
    queryset = DBInstance.objects.select_related("cluster", "cluster__department").all()
    serializer_class = DBInstanceSerializer
    search_fields = ["name", "host", "username"]
    ordering_fields = ["name", "host", "created_at", "last_probe_at"]
    filterset_fields = ["cluster", "status", "role", "cluster__department"]
    protected_message = "实例仍被其他数据引用，无法删除"

    # ------------------------------------------------------------ 探测

    @action(detail=True, methods=["post"], url_path="probe")
    def probe(self, request, pk=None):
        """主动探测实例 TCP 端口是否可达（三次握手，不发应用层数据）。"""
        instance = self.get_object()
        result = probe_tcp(instance.host, instance.port)
        instance.mark_probe(result.reachable)
        return Response(
            {
                "instance_id": instance.id,
                "host": instance.host,
                "port": instance.port,
                **result.as_dict(),
                "probed_at": localtime(instance.last_probe_at).isoformat(),
            }
        )

    # ------------------------------------------------------------ 手动轮换

    @action(detail=True, methods=["post"], url_path="rotate-password")
    def rotate_password(self, request, pk=None):
        """手动轮换单个实例密码。

        明文只在本次响应中返回一次，不落库、不写日志，方便运维取用。
        """
        instance = self.get_object()
        new_password = generate_password()
        instance.password = new_password
        instance.password_rotated_at = timezone.now()
        instance.save(update_fields=["password", "password_rotated_at", "updated_at"])
        PasswordRotationLog.objects.create(
            instance=instance,
            trigger=PasswordRotationLog.Trigger.MANUAL,
            success=True,
            message="手动轮换",
        )
        return Response(
            {
                "instance_id": instance.id,
                "password": new_password,
                "password_rotated_at": localtime(instance.password_rotated_at).isoformat(),
                "notice": "明文仅本次返回，请立即保存到密码管理系统",
            }
        )

    @action(detail=True, methods=["get"], url_path="rotation-logs")
    def rotation_logs(self, request, pk=None):
        instance = self.get_object()
        logs = instance.rotation_logs.all()[:50]
        return Response(PasswordRotationLogSerializer(logs, many=True).data)


class InstanceDailyStatViewSet(viewsets.ReadOnlyModelViewSet):
    """日统计结果只读；需要重新生成时调用 aggregate 接口。"""

    queryset = InstanceDailyStat.objects.select_related("department", "cluster").all()
    serializer_class = InstanceDailyStatSerializer
    filterset_fields = ["stat_date", "department", "cluster"]
    ordering_fields = ["stat_date", "instance_count"]

    @action(detail=False, methods=["post"], url_path="aggregate")
    def aggregate(self, request):
        """同步触发一次统计（数据量小，即时返回结果；定时任务走 Celery）。"""
        stat_date = request.data.get("stat_date") or None
        result = aggregate_daily_instance_stats(stat_date=stat_date)
        return Response(result)
