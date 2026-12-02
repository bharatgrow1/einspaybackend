from rest_framework.routers import DefaultRouter

from .views import (
    AEPSCommissionSlabViewSet,
    AEPSCommissionTransactionViewSet,
    AEPSWalletViewSet,
    AEPSSettlementChargeViewSet,
)

router = DefaultRouter()

router.register(
    "aeps-commission",
    AEPSCommissionSlabViewSet,
    basename="aeps-commission",
)

router.register(
    "aeps-commission-transactions",
    AEPSCommissionTransactionViewSet,
    basename="aeps-commission-transactions",
)


router.register(
    "aeps-settlement-charge",
    AEPSSettlementChargeViewSet,
    basename="aeps-settlement-charge",
)

router.register("aeps-wallet", AEPSWalletViewSet, basename="aeps-wallet")
urlpatterns = router.urls