from rest_framework.routers import DefaultRouter

from .report_views import AEPSReportViewSet

router = DefaultRouter()
router.register(r"transaction", AEPSReportViewSet, basename="aeps-transaction-report")

urlpatterns = router.urls
