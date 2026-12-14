"""领域服务：TCP 探测与密码生成，与 Django 视图解耦，方便单测和复用。"""
from __future__ import annotations

import secrets
import socket
import string
import time
from dataclasses import dataclass

# 去掉容易在 shell / 连接串里出问题的字符（引号、反斜杠、空格）
PASSWORD_ALPHABET = string.ascii_letters + string.digits + "!@#$%^&*()-_=+"


def generate_password(length: int = 24) -> str:
    """用 secrets 生成密码，不要用 random（可预测）。"""
    if length < 12:
        raise ValueError("密码长度不得小于 12 位")
    return "".join(secrets.choice(PASSWORD_ALPHABET) for _ in range(length))


@dataclass(frozen=True)
class ProbeResult:
    reachable: bool
    latency_ms: float
    error: str | None = None

    def as_dict(self) -> dict:
        return {
            "reachable": self.reachable,
            "latency_ms": round(self.latency_ms, 2),
            "error": self.error,
        }


def probe_tcp(host: str, port: int, timeout: float = 3.0) -> ProbeResult:
    """探测 TCP 端口是否可达。

    只做三次握手，不发任何应用层数据，因此不会影响目标实例。
    DNS 解析失败、连接被拒、超时都归为不可达，但错误信息区分开，便于排查。
    """
    started = time.perf_counter()
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            elapsed = (time.perf_counter() - started) * 1000
            return ProbeResult(True, elapsed, None)
    except socket.timeout:
        elapsed = (time.perf_counter() - started) * 1000
        return ProbeResult(False, elapsed, f"连接超时（>{timeout}s）")
    except socket.gaierror as exc:
        elapsed = (time.perf_counter() - started) * 1000
        return ProbeResult(False, elapsed, f"域名解析失败：{exc}")
    except ConnectionRefusedError:
        elapsed = (time.perf_counter() - started) * 1000
        return ProbeResult(False, elapsed, "连接被拒绝，端口未监听")
    except OSError as exc:
        elapsed = (time.perf_counter() - started) * 1000
        return ProbeResult(False, elapsed, f"网络错误：{exc}")
