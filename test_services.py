"""单元测试：加密字段、TCP 探测、密码生成。"""
from django.test import TestCase

from core.models import Cluster, DBInstance, Department
from core.services import generate_password, probe_tcp


class CryptoFieldTests(TestCase):
    def setUp(self):
        self.dept = Department.objects.create(name="基础架构部", code="infra")
        self.cluster = Cluster.objects.create(name="订单库集群", code="order-mysql", department=self.dept)

    def test_password_encrypted_at_rest_and_decrypted_on_read(self):
        instance = DBInstance.objects.create(
            name="order-mysql-01",
            host="10.0.0.11",
            port=3306,
            cluster=self.cluster,
            username="app",
            password="SuperSecret123!",
        )

        # ORM 读出明文
        self.assertEqual(DBInstance.objects.get(pk=instance.pk).password, "SuperSecret123!")

        # 直接查底层表，落库必须是密文
        from django.db import connection

        with connection.cursor() as cursor:
            cursor.execute("SELECT password FROM core_dbinstance WHERE id = %s", [instance.pk])
            raw = cursor.fetchone()[0]

        self.assertNotIn("SuperSecret123!", raw)
        self.assertTrue(raw.startswith("fernet:v1:"))

    def test_repr_does_not_leak_password(self):
        instance = DBInstance.objects.create(
            name="order-mysql-02", host="10.0.0.12", port=3306, cluster=self.cluster, password="TopSecret!"
        )
        self.assertNotIn("TopSecret!", repr(instance))


class PasswordGeneratorTests(TestCase):
    def test_generate_password_length_and_charset(self):
        pwd = generate_password(32)
        self.assertEqual(len(pwd), 32)
        self.assertTrue(any(c.isdigit() for c in pwd))
        self.assertTrue(any(c.isalpha() for c in pwd))

    def test_rejects_short_length(self):
        with self.assertRaises(ValueError):
            generate_password(8)


class ProbeTests(TestCase):
    def test_probe_reachable_local_port(self):
        import socket

        server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        try:
            result = probe_tcp("127.0.0.1", port, timeout=2)
            self.assertTrue(result.reachable)
            self.assertIsNone(result.error)
            self.assertGreaterEqual(result.latency_ms, 0)
        finally:
            server.close()

    def test_probe_unreachable_closed_port(self):
        import socket

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        sock.close()  # 立刻释放，端口无人监听

        result = probe_tcp("127.0.0.1", port, timeout=1)
        self.assertFalse(result.reachable)
        self.assertIsNotNone(result.error)
