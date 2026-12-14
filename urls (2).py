from django.urls import include, path
from rest_framework.routers import DefaultRouter

from core.views import ClusterViewSet, DBInstanceViewSet, DepartmentViewSet, InstanceDailyStatViewSet

router = DefaultRouter()
router.register("departments", DepartmentViewSet, basename="department")
router.register("clusters", ClusterViewSet, basename="cluster")
router.register("instances", DBInstanceViewSet, basename="instance")
router.register("stats/daily", InstanceDailyStatViewSet, basename="daily-stat")

urlpatterns = [
    path("", include(router.urls)),
]
