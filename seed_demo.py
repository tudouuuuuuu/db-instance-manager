"""生成演示数据，方便本地快速看到接口效果。

用法：python manage.py seed_demo
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.models import Cluster, DBInstance, Department
from core.services import generate_password


class Command(BaseCommand):
    help = "创建演示用的部门 / 集群 / 实例数据"

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true", help="先清空现有数据再生成")

    def handle(self, *args, **options):
        if options["reset"]:
            DBInstance.objects.all().delete()
            Cluster.objects.all().delete()
            Department.objects.all().delete()
            self.stdout.write(self.style.WARNING("已清空现有数据"))

        blueprint = [
            ("基础架构部", "infra", "张三", [
                ("订单库集群", "order-mysql", "mysql", "cn-hangzhou", [
                    ("order-mysql-01", "127.0.0.1", 3306, "master"),
                    ("order-mysql-02", "127.0.0.1", 3307, "slave"),
                ]),
                ("用户库集群", "user-mysql", "mysql", "cn-hangzhou", [
                    ("user-mysql-01", "127.0.0.1", 3308, "master"),
                ]),
            ]),
            ("支付部", "pay", "李四", [
                ("支付库集群", "pay-postgres", "postgresql", "cn-shanghai", [
                    ("pay-pg-01", "127.0.0.1", 5432, "master"),
                    ("pay-pg-02", "10.0.1.20", 5432, "slave"),
                ]),
            ]),
            ("数据平台部", "data", "王五", [
                ("缓存集群", "cache-redis", "redis", "cn-beijing", [
                    ("cache-redis-01", "127.0.0.1", 6379, "master"),
                    ("cache-redis-02", "10.0.2.11", 6379, "slave"),
                    ("cache-redis-03", "10.0.2.12", 6379, "slave"),
                ]),
            ]),
        ]

        created_dept = created_cluster = created_instance = 0
        now = timezone.now()

        for dept_name, dept_code, owner, clusters in blueprint:
            dept, is_new = Department.objects.get_or_create(
                code=dept_code, defaults={"name": dept_name, "owner": owner}
            )
            created_dept += int(is_new)

            for cluster_name, cluster_code, engine, region, instances in clusters:
                cluster, is_new = Cluster.objects.get_or_create(
                    code=cluster_code,
                    defaults={
                        "name": cluster_name,
                        "department": dept,
                        "engine": engine,
                        "region": region,
                    },
                )
                created_cluster += int(is_new)

                for name, host, port, role in instances:
                    _, is_new = DBInstance.objects.get_or_create(
                        host=host,
                        port=port,
                        defaults={
                            "name": name,
                            "cluster": cluster,
                            "role": role,
                            "username": "app",
                            "password": generate_password(),
                            "password_rotated_at": now,
                        },
                    )
                    created_instance += int(is_new)

        self.stdout.write(
            self.style.SUCCESS(
                f"演示数据就绪：新增部门 {created_dept}、集群 {created_cluster}、实例 {created_instance}"
            )
        )
        self.stdout.write(f"当前总量：部门 {Department.objects.count()}、集群 {Cluster.objects.count()}、实例 {DBInstance.objects.count()}")
