"""接口测试：CRUD、探测 API、手动轮换、保护性删除。"""
from django.test import TestCase
from rest_framework.test import APIClient

from core.models import Cluster, DBInstance, Department, PasswordRotationLog


class CRUDApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.dept = Department.objects.create(name="基础架构部", code="infra")
        self.cluster = Cluster.objects.create(name="订单库集群", code="order-mysql", department=self.dept)

    def test_department_crud(self):
        # 创建
        resp = self.client.post("/api/departments/", {"name": "支付部", "code": "pay"}, format="json")
        self.assertEqual(resp.status_code, 201, resp.content)
        dept_id = resp.json()["id"]

        # 列表 + 搜索
        resp = self.client.get("/api/departments/?search=pay")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["count"], 1)

        # 更新
        resp = self.client.patch(f"/api/departments/{dept_id}/", {"owner": "张三"}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["owner"], "张三")

        # 删除
        resp = self.client.delete(f"/api/departments/{dept_id}/")
        self.assertEqual(resp.status_code, 204)

    def test_instance_create_autofills_password_and_hides_it(self):
        resp = self.client.post(
            "/api/instances/",
            {"name": "order-01", "host": "10.0.0.1", "port": 3306, "cluster": self.cluster.id},
            format="json",
        )
        self.assertEqual(resp.status_code, 201, resp.content)
        body = resp.json()
        self.assertNotIn("password", body)
        self.assertTrue(body["has_password"])

    def test_instance_list_never_exposes_password(self):
        DBInstance.objects.create(
            name="order-02", host="10.0.0.2", port=3306, cluster=self.cluster, password="PlainTextPwd!"
        )
        resp = self.client.get("/api/instances/")
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn("PlainTextPwd!", resp.content.decode())
        self.assertNotIn("fernet:v1:", resp.content.decode())

    def test_duplicate_host_port_rejected(self):
        DBInstance.objects.create(name="a", host="10.0.0.9", port=3306, cluster=self.cluster)
        resp = self.client.post(
            "/api/instances/",
            {"name": "b", "host": "10.0.0.9", "port": 3306, "cluster": self.cluster.id},
            format="json",
        )
        self.assertEqual(resp.status_code, 400)

    def test_delete_department_with_cluster_returns_409(self):
        resp = self.client.delete(f"/api/departments/{self.dept.id}/")
        self.assertEqual(resp.status_code, 409)
        self.assertTrue(Department.objects.filter(pk=self.dept.pk).exists())


class ProbeAndRotateApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        dept = Department.objects.create(name="基础架构部", code="infra")
        cluster = Cluster.objects.create(name="订单库集群", code="order-mysql", department=dept)
        self.instance = DBInstance.objects.create(
            name="order-01", host="127.0.0.1", port=1, cluster=cluster, password="OldPassword123"
        )

    def test_probe_api_updates_status(self):
        resp = self.client.post(f"/api/instances/{self.instance.id}/probe/")
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()
        self.assertIn("reachable", body)
        self.assertIn("latency_ms", body)

        self.instance.refresh_from_db()
        self.assertIsNotNone(self.instance.last_probe_at)
        self.assertEqual(self.instance.last_probe_ok, body["reachable"])

    def test_manual_rotate_returns_new_password_once_and_logs(self):
        old_password = DBInstance.objects.get(pk=self.instance.pk).password
        resp = self.client.post(f"/api/instances/{self.instance.id}/rotate-password/")
        self.assertEqual(resp.status_code, 200, resp.content)
        body = resp.json()

        new_password = DBInstance.objects.get(pk=self.instance.pk).password
        self.assertNotEqual(old_password, new_password)
        self.assertEqual(body["password"], new_password)
        self.assertEqual(PasswordRotationLog.objects.filter(instance=self.instance).count(), 1)

    def test_rotation_logs_endpoint(self):
        PasswordRotationLog.objects.create(instance=self.instance, message="初始化")
        resp = self.client.get(f"/api/instances/{self.instance.id}/rotation-logs/")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(len(resp.json()), 1)
