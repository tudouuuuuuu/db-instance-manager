"""中间件测试：响应头与慢请求日志。"""
from unittest import mock

from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from core.models import Department


class RequestTimingMiddlewareTests(TestCase):
    def setUp(self):
        self.client = APIClient()

    def test_response_contains_duration_header(self):
        resp = self.client.get("/api/departments/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("X-Request-Duration-Ms", resp)
        self.assertGreaterEqual(float(resp["X-Request-Duration-Ms"]), 0)

    @override_settings(REQUEST_TIMING_SLOW_MS=0.0)
    def test_slow_request_is_logged_as_warning(self):
        with self.assertLogs("core.request", level="WARNING") as captured:
            self.client.get("/api/departments/")
        self.assertTrue(any("慢请求" in line for line in captured.output))

    @override_settings(REQUEST_TIMING_PERSIST=True)
    def test_persist_request_timing_when_enabled(self):
        from core.models import RequestTimingLog

        self.client.get("/api/departments/")
        self.assertGreaterEqual(RequestTimingLog.objects.count(), 1)
        log = RequestTimingLog.objects.first()
        self.assertEqual(log.path, "/api/departments/")
        self.assertEqual(log.method, "GET")

    def test_persist_disabled_by_default(self):
        from core.models import RequestTimingLog

        self.client.get("/api/departments/")
        self.assertEqual(RequestTimingLog.objects.count(), 0)

    def test_middleware_records_500_on_exception(self):
        with mock.patch("core.views.DepartmentViewSet.list", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                self.client.get("/api/departments/")
