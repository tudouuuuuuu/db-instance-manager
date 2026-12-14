"""请求耗时中间件。

放在 MIDDLEWARE 最前面，统计到的是「进入 Django → 返回响应」的完整耗时。
响应头 X-Request-Duration-Ms 便于前端/网关直接观测。
"""
from __future__ import annotations

import logging
import time

from django.conf import settings

logger = logging.getLogger("core.request")

HEADER_NAME = "X-Request-Duration-Ms"


class RequestTimingMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response
        self.slow_threshold_ms = float(getattr(settings, "REQUEST_TIMING_SLOW_MS", 500))
        self.persist = bool(getattr(settings, "REQUEST_TIMING_PERSIST", False))

    def __call__(self, request):
        started = time.perf_counter()
        response = None
        try:
            response = self.get_response(request)
            return response
        finally:
            duration_ms = (time.perf_counter() - started) * 1000
            status_code = getattr(response, "status_code", 500)
            self._log(request, status_code, duration_ms)
            if response is not None:
                response[HEADER_NAME] = f"{duration_ms:.2f}"

    # ------------------------------------------------------------------

    def _log(self, request, status_code: int, duration_ms: float) -> None:
        message = "%s %s -> %s in %.2fms"
        args = (request.method, request.get_full_path(), status_code, duration_ms)
        if duration_ms >= self.slow_threshold_ms:
            logger.warning("慢请求 " + message, *args)
        else:
            logger.info(message, *args)

        if self.persist:
            self._persist(request, status_code, duration_ms)

    def _persist(self, request, status_code: int, duration_ms: float) -> None:
        """落库失败不能影响主请求，因此整体兜底。"""
        try:
            from core.models import RequestTimingLog

            RequestTimingLog.objects.create(
                method=request.method,
                path=request.get_full_path()[:255],
                status_code=status_code,
                duration_ms=round(duration_ms, 2),
            )
        except Exception:  # noqa: BLE001
            logger.exception("请求耗时落库失败")
