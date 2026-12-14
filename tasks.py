"""Celery 任务：密码轮换、每日统计、批量探测。"""
from __future__ import annotations

import logging

from celery import shared_task
from django.db import transaction
from django.db.models import Count
from django.utils import timezone
from django.utils.dateparse import parse_date

from core.models import DBInstance, InstanceDailyStat, PasswordRotationLog
from core.services import generate_password, probe_tcp

logger = logging.getLogger("core.tasks")


@shared_task(bind=True, name="core.tasks.rotate_instance_passwords")
def rotate_instance_passwords(self, length: int = 24):
    """每 12 小时轮换全部实例密码。

    单条失败不阻断整批：记录失败日志后继续，最后返回汇总。
    密码本身不进入日志和任务返回值。
    """
    rotated, failed = 0, 0
    for instance in DBInstance.objects.all().iterator():
        try:
            instance.password = generate_password(length)
            instance.password_rotated_at = timezone.now()
            instance.save(update_fields=["password", "password_rotated_at", "updated_at"])
            PasswordRotationLog.objects.create(
                instance=instance,
                trigger=PasswordRotationLog.Trigger.SCHEDULED,
                success=True,
                message="定时轮换",
            )
            rotated += 1
        except Exception as exc:  # noqa: BLE001 - 单实例异常不能影响整批
            failed += 1
            logger.exception("实例 %s 密码轮换失败", instance.pk)
            PasswordRotationLog.objects.create(
                instance=instance,
                trigger=PasswordRotationLog.Trigger.SCHEDULED,
                success=False,
                message=f"轮换失败：{type(exc).__name__}",
            )

    logger.info("密码轮换完成：成功 %s 个，失败 %s 个", rotated, failed)
    return {"rotated": rotated, "failed": failed}


@shared_task(bind=True, name="core.tasks.aggregate_daily_instance_stats")
def aggregate_daily_instance_stats(self, stat_date: str | None = None):
    """每天 00:00 按「部门 × 集群」统计实例数量并入库。

    幂等实现：先删除该日期已有结果，再批量写入，重复执行不会产生重复行。
    """
    if stat_date:
        target_date = parse_date(stat_date) if isinstance(stat_date, str) else stat_date
        if target_date is None:
            raise ValueError(f"非法日期格式：{stat_date}，应为 YYYY-MM-DD")
    else:
        target_date = timezone.localdate()

    rows = (
        DBInstance.objects.values("cluster__department_id", "cluster_id")
        .annotate(total=Count("id"))
        .order_by()
    )

    payload = [
        InstanceDailyStat(
            stat_date=target_date,
            department_id=row["cluster__department_id"],
            cluster_id=row["cluster_id"],
            instance_count=row["total"],
        )
        for row in rows
    ]

    with transaction.atomic():
        deleted, _ = InstanceDailyStat.objects.filter(stat_date=target_date).delete()
        InstanceDailyStat.objects.bulk_create(payload, batch_size=500)

    logger.info("统计完成：日期 %s，写入 %s 行，覆盖旧数据 %s 行", target_date, len(payload), deleted)
    return {
        "stat_date": str(target_date),
        "rows_written": len(payload),
        "rows_replaced": deleted,
    }


@shared_task(bind=True, name="core.tasks.probe_all_instances")
def probe_all_instances(self, timeout: float = 3.0):
    """批量探测全部实例，更新在线状态（可选扩展：定时巡检）。"""
    reachable = 0
    total = 0
    for instance in DBInstance.objects.all().iterator():
        total += 1
        result = probe_tcp(instance.host, instance.port, timeout=timeout)
        instance.mark_probe(result.reachable)
        if result.reachable:
            reachable += 1
    logger.info("批量探测完成：%s/%s 可达", reachable, total)
    return {"total": total, "reachable": reachable, "unreachable": total - reachable}
