"""Celery 任务测试：密码轮换、每日统计幂等性。"""
from django.test import TestCase
from django.utils import timezone

from core.models import Cluster, DBInstance, Department, InstanceDailyStat, PasswordRotationLog
from core.tasks import aggregate_daily_instance_stats, rotate_instance_passwords


class RotationTaskTests(TestCase):
    def setUp(self):
        dept = Department.objects.create(name="基础架构部", code="infra")
        cluster = Cluster.objects.create(name="订单库集群", code="order-mysql", department=dept)
        self.instances = [
            DBInstance.objects.create(name=f"order-{i}", host=f"10.0.0.{i}", port=3306, cluster=cluster, password="Init123456!")
            for i in range(1, 4)
        ]

    def test_rotate_all_instances(self):
        before = {i.pk: DBInstance.objects.get(pk=i.pk).password for i in self.instances}
        result = rotate_instance_passwords()

        self.assertEqual(result["rotated"], 3)
        self.assertEqual(result["failed"], 0)
        for pk, old in before.items():
            new = DBInstance.objects.get(pk=pk).password
            self.assertNotEqual(old, new)
            self.assertEqual(len(new), 24)

        self.assertEqual(PasswordRotationLog.objects.count(), 3)
        self.assertTrue(all(i.password_rotated_at for i in DBInstance.objects.all()))

    def test_rotate_does_not_write_plaintext_to_log(self):
        rotate_instance_passwords()
        current = DBInstance.objects.get(pk=self.instances[0].pk).password
        for log in PasswordRotationLog.objects.all():
            self.assertNotIn(current, log.message)


class DailyStatTaskTests(TestCase):
    def setUp(self):
        self.dept_a = Department.objects.create(name="基础架构部", code="infra")
        self.dept_b = Department.objects.create(name="支付部", code="pay")
        self.cluster_a1 = Cluster.objects.create(name="订单库", code="order-mysql", department=self.dept_a)
        self.cluster_a2 = Cluster.objects.create(name="用户库", code="user-mysql", department=self.dept_a)
        self.cluster_b1 = Cluster.objects.create(name="支付库", code="pay-mysql", department=self.dept_b)

        for i in range(3):
            DBInstance.objects.create(name=f"a1-{i}", host=f"10.1.0.{i}", port=3306, cluster=self.cluster_a1)
        for i in range(2):
            DBInstance.objects.create(name=f"a2-{i}", host=f"10.2.0.{i}", port=3306, cluster=self.cluster_a2)
        DBInstance.objects.create(name="b1-0", host="10.3.0.0", port=3306, cluster=self.cluster_b1)

    def test_aggregate_by_department_and_cluster(self):
        result = aggregate_daily_instance_stats()
        today = str(timezone.localdate())
        self.assertEqual(result["stat_date"], today)
        self.assertEqual(result["rows_written"], 3)

        stats = {s.cluster.code: s.instance_count for s in InstanceDailyStat.objects.filter(stat_date=today)}
        self.assertEqual(stats, {"order-mysql": 3, "user-mysql": 2, "pay-mysql": 1})

    def test_aggregate_is_idempotent(self):
        aggregate_daily_instance_stats()
        aggregate_daily_instance_stats()
        today = timezone.localdate()
        self.assertEqual(InstanceDailyStat.objects.filter(stat_date=today).count(), 3)

    def test_aggregate_reflects_instance_changes(self):
        aggregate_daily_instance_stats()
        DBInstance.objects.create(name="a1-new", host="10.1.0.99", port=3306, cluster=self.cluster_a1)
        aggregate_daily_instance_stats()

        today = timezone.localdate()
        row = InstanceDailyStat.objects.get(stat_date=today, cluster=self.cluster_a1)
        self.assertEqual(row.instance_count, 4)

    def test_aggregate_specific_date(self):
        result = aggregate_daily_instance_stats(stat_date="2026-01-01")
        self.assertEqual(result["stat_date"], "2026-01-01")
        self.assertEqual(InstanceDailyStat.objects.filter(stat_date="2026-01-01").count(), 3)

    def test_aggregate_rejects_bad_date(self):
        with self.assertRaises(ValueError):
            aggregate_daily_instance_stats(stat_date="2026-13-40")
