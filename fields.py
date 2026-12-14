"""自定义模型字段：透明加解密。"""
from __future__ import annotations

from django.db import models

from core.crypto import decrypt, encrypt


class EncryptedTextField(models.TextField):
    """写入时加密、读取时解密的文本字段。

    注意：由于落库内容是密文，该字段**不能用于查询过滤、排序或唯一约束**，
    需要按敏感值检索时应另建不可逆哈希列（如 hmac 摘要）。
    """

    description = "Fernet 加密存储的文本"

    def get_prep_value(self, value):
        if value is None or value == "":
            return value
        return encrypt(str(value))

    def from_db_value(self, value, expression, connection):
        if value is None:
            return value
        try:
            return decrypt(value)
        except ValueError:
            # 密钥不匹配时不让整个查询集崩掉，交由业务层判断
            return None
