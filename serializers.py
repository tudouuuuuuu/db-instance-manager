"""序列化层：对外不返回密码，只返回是否已设置。"""
from __future__ import annotations

from rest_framework import serializers

from core.models import (
    Cluster,
    DBInstance,
    Department,
    InstanceDailyStat,
    PasswordRotationLog,
    RequestTimingLog,
)
from core.services import generate_password


class DepartmentSerializer(serializers.ModelSerializer):
    cluster_count = serializers.IntegerField(source="clusters.count", read_only=True)

    class Meta:
        model = Department
        fields = ["id", "name", "code", "owner", "description", "cluster_count", "created_at", "updated_at"]
        read_only_fields = ["id", "created_at", "updated_at"]


class ClusterSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    instance_count = serializers.IntegerField(source="instances.count", read_only=True)

    class Meta:
        model = Cluster
        fields = [
            "id",
            "name",
            "code",
            "department",
            "department_name",
            "engine",
            "region",
            "description",
            "instance_count",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "created_at", "updated_at"]


class DBInstanceSerializer(serializers.ModelSerializer):
    # 只写不读：任何读接口都不会吐出密码
    password = serializers.CharField(write_only=True, required=False, allow_blank=True, max_length=128)
    has_password = serializers.BooleanField(read_only=True)
    cluster_name = serializers.CharField(source="cluster.name", read_only=True)
    department_name = serializers.CharField(source="cluster.department.name", read_only=True)

    class Meta:
        model = DBInstance
        fields = [
            "id",
            "name",
            "host",
            "port",
            "cluster",
            "cluster_name",
            "department_name",
            "role",
            "username",
            "password",
            "has_password",
            "password_rotated_at",
            "status",
            "last_probe_at",
            "last_probe_ok",
            "created_at",
            "updated_at",
        ]
        read_only_fields = ["id", "password_rotated_at", "last_probe_at", "last_probe_ok", "created_at", "updated_at"]

    def validate_port(self, value: int) -> int:
        if not 1 <= value <= 65535:
            raise serializers.ValidationError("端口必须在 1-65535 之间")
        return value

    def create(self, validated_data):
        # 未显式提供密码时自动生成一个，保证「每个实例都有账号密码」这一约束
        if not validated_data.get("password"):
            validated_data["password"] = generate_password()
        return super().create(validated_data)


class PasswordRotationLogSerializer(serializers.ModelSerializer):
    instance_name = serializers.CharField(source="instance.name", read_only=True)

    class Meta:
        model = PasswordRotationLog
        fields = ["id", "instance", "instance_name", "rotated_at", "trigger", "success", "message"]
        read_only_fields = fields


class InstanceDailyStatSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source="department.name", read_only=True)
    department_code = serializers.CharField(source="department.code", read_only=True)
    cluster_name = serializers.CharField(source="cluster.name", read_only=True)
    cluster_code = serializers.CharField(source="cluster.code", read_only=True)

    class Meta:
        model = InstanceDailyStat
        fields = [
            "id",
            "stat_date",
            "department",
            "department_name",
            "department_code",
            "cluster",
            "cluster_name",
            "cluster_code",
            "instance_count",
            "created_at",
        ]
        read_only_fields = fields


class RequestTimingLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = RequestTimingLog
        fields = ["id", "method", "path", "status_code", "duration_ms", "created_at"]
        read_only_fields = fields
