"""保证 Django 启动时 Celery app 一定被加载，否则 @shared_task 找不到注册表。"""
from .celery import app as celery_app

__all__ = ("celery_app",)
