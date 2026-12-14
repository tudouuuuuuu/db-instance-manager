"""对称加密工具：敏感字段落库前用 Fernet 加密。

设计要点：
- 密钥只从 settings/env 读取，不硬编码在业务代码里；
- 加密结果带版本前缀 ``fernet:v1:``，为将来轮换密钥、平滑迁移留出识别位；
- 解密失败抛 ``ValueError``，由调用方决定是降级还是报错，不静默返回垃圾数据。
"""
from __future__ import annotations

from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings

PREFIX = "fernet:v1:"


@lru_cache(maxsize=8)
def _cipher(key: str) -> Fernet:
    """按密钥缓存 Fernet 实例，避免每次加解密都重新构造。"""
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt(plaintext: str) -> str:
    if plaintext is None:
        return None
    token = _cipher(settings.FIELD_ENCRYPTION_KEY).encrypt(plaintext.encode("utf-8"))
    return PREFIX + token.decode("ascii")


def decrypt(ciphertext: str) -> str:
    if ciphertext is None:
        return None
    token = ciphertext[len(PREFIX):] if ciphertext.startswith(PREFIX) else ciphertext
    try:
        return _cipher(settings.FIELD_ENCRYPTION_KEY).decrypt(token.encode("ascii")).decode("utf-8")
    except (InvalidToken, ValueError) as exc:
        raise ValueError("密文无法解密：密钥不匹配或数据被篡改") from exc


def is_encrypted(value: str) -> bool:
    return isinstance(value, str) and value.startswith(PREFIX)
