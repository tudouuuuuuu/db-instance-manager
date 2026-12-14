"""数据库实例管理系统的领域模型。

层级：部门（Department）→ 集群（Cluster）→ 实例（DBInstance）。
"""
from __future__ import annotations

from django.db import models
from django.utils import timezone

from core.fields import EncryptedTextField


class TimeStampedModel(models.Model):
    created_at = models.DateTimeField("创建时间", auto_now_add=True)
    updated_at = models.DateTimeField("更新时间", auto_now=True)

    class Meta:
        abstract = True


class Department(TimeStampedModel):
    """部门：实例归属的组织单元。"""

    name = models.CharField("部门名称", max_length=64, unique=True)
    code = models.CharField("部门编码", max_length=32, unique=True)
    owner = models.CharField("负责人", max_length=64, blank=True, default="")
    description = models.TextField("备注", blank=True, default="")

    class Meta:
        db_table = "core_department"
        verbose_name = "部门"
        verbose_name_plural = "部门"
        ordering = ["code"]

    def __str__(self) -> str:
        return f"{self.name}({self.code})"


class Cluster(TimeStampedModel):
    """集群：同一部门下的一组实例，按引擎和地域划分。"""

    class Engine(models.TextChoices):
        MYSQL = "mysql", "MySQL"
        POSTGRESQL = "postgresql", "PostgreSQL"
        REDIS = "redis", "Redis"
        MONGODB = "mongodb", "MongoDB"
        OTHER = "other", "其他"

    name = models.CharField("集群名称", max_length=64)
    code = models.CharField("集群编码", max_length=64, unique=True)
    department = models.ForeignKey(
        Department,
        verbose_name="所属部门",
        related_name="clusters",
        on_delete=models.PROTECT,  # 部门下还有集群时禁止删除，避免孤儿数据
    )
    engine = models.CharField("数据库引擎", max_length=16, choices=Engine.choices, default=Engine.MYSQL)
    region = models.CharField("地域", max_length=32, blank=True, default="")
    description = models.TextField("备注", blank=True, default="")

    class Meta:
        db_table = "core_cluster"
        verbose_name = "集群"
        verbose_name_plural = "集群"
        ordering = ["department__code", "code"]
        constraints = [
            models.UniqueConstraint(fields=["department", "name"], name="uniq_cluster_name_per_department"),
        ]

    def __str__(self) -> str:
        return f"{self.name}({self.code})"


class DBInstance(TimeStampedModel):
    """数据库实例：真正的被管理对象，账号密码加密存储。"""

    class Role(models.TextChoices):
        MASTER = "master", "主库"
        SLAVE = "slave", "从库"
        PROXY = "proxy", "代理"

    class Status(models.TextChoices):
        ONLINE = "online", "在线"
        OFFLINE = "offline", "离线"
        UNKNOWN = "unknown", "未知"

    name = models.CharField("实例名称", max_length=64)
    host = models.CharField("主机地址", max_length=128)
    port = models.PositiveIntegerField("端口", default=3306)
    cluster = models.ForeignKey(
        Cluster,
        verbose_name="所属集群",
        related_name="instances",
        on_delete=models.PROTECT,
    )
    role = models.CharField("角色", max_length=16, choices=Role.choices, default=Role.MASTER)
    username = models.CharField("账号", max_length=64, default="root")
    password = EncryptedTextField("密码（加密存储）", blank=True, default="")
    password_rotated_at = models.DateTimeField("密码最近轮换时间", null=True, blank=True)
    status = models.CharField("状态", max_length=16, choices=Status.choices, default=Status.UNKNOWN)
    last_probe_at = models.DateTimeField("最近探测时间", null=True, blank=True)
    last_probe_ok = models.BooleanField("最近探测是否可达", null=True, blank=True)

    class Meta:
        db_table = "core_dbinstance"
        verbose_name = "数据库实例"
        verbose_name_plural = "数据库实例"
        ordering = ["cluster__code", "name"]
        constraints = [
            models.UniqueConstraint(fields=["host", "port"], name="uniq_instance_host_port"),
        ]
        indexes = [
            models.Index(fields=["cluster", "status"], name="idx_instance_cluster_status"),
        ]

    def __str__(self) -> str:
        return f"{self.name}@{self.host}:{self.port}"

    def __repr__(self) -> str:  # 防止密码意外进入日志
        return f"<DBInstance id={self.pk} {self.host}:{self.port}>"

    @property
    def has_password(self) -> bool:
        return bool(self.password)

    def mark_probe(self, reachable: bool) -> None:
        self.last_probe_at = timezone.now()
        self.last_probe_ok = reachable
        self.status = self.Status.ONLINE if reachable else self.Status.OFFLINE
        self.save(update_fields=["last_probe_at", "last_probe_ok", "status", "updated_at"])


class PasswordRotationLog(models.Model):
    """密码轮换审计日志：只记录事件，不记录任何密码明文或密文。"""

    class Trigger(models.TextChoices):
        SCHEDULED = "scheduled", "定时任务"
        MANUAL = "manual", "手动触发"

    instance = models.ForeignKey(DBInstance, verbose_name="实例", related_name="rotation_logs", on_delete=models.CASCADE)
    rotated_at = models.DateTimeField("轮换时间", default=timezone.now)
    trigger = models.CharField("触发方式", max_length=16, choices=Trigger.choices, default=Trigger.SCHEDULED)
    success = models.BooleanField("是否成功", default=True)
    message = models.CharField("说明", max_length=255, blank=True, default="")

    class Meta:
        db_table = "core_passwordrotationlog"
        verbose_name = "密码轮换日志"
        verbose_name_plural = "密码轮换日志"
        ordering = ["-rotated_at"]
        indexes = [models.Index(fields=["instance", "-rotated_at"], name="idx_rotation_instance_time")]


class InstanceDailyStat(models.Model):
    """每日实例数量统计：按「部门 × 集群」维度落库，任务可重复执行（幂等）。"""

    stat_date = models.DateField("统计日期")
    department = models.ForeignKey(Department, verbose_name="部门", related_name="daily_stats", on_delete=models.CASCADE)
    cluster = models.ForeignKey(Cluster, verbose_name="集群", related_name="daily_stats", on_delete=models.CASCADE)
    instance_count = models.PositiveIntegerField("实例数量", default=0)
    created_at = models.DateTimeField("生成时间", auto_now_add=True)

    class Meta:
        db_table = "core_instancedailystat"
        verbose_name = "实例数量日统计"
        verbose_name_plural = "实例数量日统计"
        ordering = ["-stat_date", "department__code", "cluster__code"]
        constraints = [
            models.UniqueConstraint(
                fields=["stat_date", "department", "cluster"], name="uniq_daily_stat_dimension"
            ),
        ]
        indexes = [models.Index(fields=["stat_date"], name="idx_daily_stat_date")]

    def __str__(self) -> str:
        return f"{self.stat_date} {self.department.code}/{self.cluster.code}={self.instance_count}"


class RequestTimingLog(models.Model):
    """请求耗时明细（可选，默认关闭）。

    高频写入会拖慢主库，默认只打日志；需要审计或做慢接口排行时，
    把 REQUEST_TIMING_PERSIST 打开，或改为异步写 ClickHouse / ES。
    """

    method = models.CharField("方法", max_length=10)
    path = models.CharField("路径", max_length=255)
    status_code = models.PositiveIntegerField("状态码", default=0)
    duration_ms = models.FloatField("耗时（毫秒）")
    created_at = models.DateTimeField("记录时间", auto_now_add=True)

    class Meta:
        db_table = "core_requesttiminglog"
        verbose_name = "请求耗时"
        verbose_name_plural = "请求耗时"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["-created_at"], name="idx_request_timing_time")]
