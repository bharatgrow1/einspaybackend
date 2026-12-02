from django.db import transaction
from django.db.models import Q

from rest_framework import status, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.exceptions import PermissionDenied
from .models import AEPSWallet

from .models import AEPSCommissionSlab, AEPSCommissionTransaction, AEPSSettlementCharge
from .serializers import AEPSCommissionSlabSerializer, AEPSSettlementChargeSerializer
from .services import (
    calculate_aeps_commission,
    process_aeps_commission,
)
from .serializers import (
    AEPSCommissionSlabSerializer,
    AEPSCommissionTransactionSerializer,
)
from .serializers import AEPSWalletSerializer, AEPSWalletTransactionSerializer

from .services import get_settlement_charge_slab

ROLE_LEVEL = {
    "retailer": 1,
    "dealer": 2,
    "master": 3,
    "admin": 4,
    "superadmin": 5,
}


class AEPSCommissionSlabViewSet(viewsets.ModelViewSet):

    permission_classes = [IsAuthenticated]

    serializer_class = AEPSCommissionSlabSerializer

    queryset = (
        AEPSCommissionSlab.objects
        .select_related("commission_plan")
        .all()
    )

    def get_queryset(self):

        qs = super().get_queryset()

        plan = self.request.query_params.get(
            "commission_plan"
        )

        service_type = self.request.query_params.get(
            "service_type"
        )

        is_active = self.request.query_params.get(
            "is_active"
        )

        if plan:
            qs = qs.filter(
                commission_plan_id=plan
            )

        if service_type:
            qs = qs.filter(
                service_type=int(service_type)
            )

        if is_active is not None:
            qs = qs.filter(
                is_active=is_active.lower() == "true"
            )

        return qs

    def check_write_permission(self):

        role = getattr(
            self.request.user,
            "role",
            "retailer",
        )

        if ROLE_LEVEL.get(role, 0) < 4:
            raise PermissionDenied(
                "Only Admin, Superadmin or higher roles can manage AEPS commission."
            )

    def perform_create(self, serializer):

        self.check_write_permission()

        serializer.save(
            created_by=self.request.user
        )

    def perform_update(self, serializer):

        self.check_write_permission()

        serializer.save()

    def perform_destroy(self, instance):

        role = getattr(
            self.request.user,
            "role",
            "retailer",
        )

        if role != "superadmin":
            raise PermissionDenied(
                "Only Superadmin can delete AEPS commission slabs."
            )

        instance.delete()

    @action(
        detail=False,
        methods=["post"],
        url_path="upsert",
    )
    def upsert(self, request):

        self.check_write_permission()

        serializer = self.get_serializer(
            data=request.data
        )

        serializer.is_valid(
            raise_exception=True
        )

        data = serializer.validated_data

        lookup = {
            "commission_plan": data["commission_plan"],
            "service_type": data["service_type"],
            "min_amount": data["min_amount"],
            "max_amount": data["max_amount"],
        }

        existing = (
            AEPSCommissionSlab.objects
            .filter(**lookup)
            .first()
        )

        if existing:

            serializer = self.get_serializer(
                existing,
                data=request.data,
                partial=True,
            )

            serializer.is_valid(
                raise_exception=True
            )

            serializer.save()

            return Response(
                {
                    "success": True,
                    "message": "AEPS commission updated successfully.",
                    "data": serializer.data,
                },
                status=status.HTTP_200_OK,
            )

        serializer.save(
            created_by=request.user
        )

        return Response(
            {
                "success": True,
                "message": "AEPS commission created successfully.",
                "data": serializer.data,
            },
            status=status.HTTP_201_CREATED,
        )

    @action(
        detail=False,
        methods=["get"],
        url_path="configuration",
    )
    def configuration(self, request):

        plan = request.query_params.get(
            "commission_plan"
        )

        service_type = request.query_params.get(
            "service_type"
        )

        if not plan or not service_type:
            return Response(
                {
                    "error": (
                        "commission_plan and service_type "
                        "are required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        slabs = self.get_queryset().filter(
            commission_plan_id=plan,
            service_type=int(service_type),
        )

        serializer = self.get_serializer(
            slabs,
            many=True,
        )

        return Response({
            "success": True,
            "commission_plan": int(plan),
            "service_type": int(service_type),
            "count": slabs.count(),
            "results": serializer.data,
        })

    @action(
        detail=False,
        methods=["post"],
        url_path="preview",
    )
    def preview(self, request):

        plan_id = request.data.get(
            "commission_plan"
        )

        service_type = request.data.get(
            "service_type"
        )

        amount = request.data.get(
            "amount"
        )

        if not all([
            plan_id,
            service_type,
            amount is not None,
        ]):
            return Response(
                {
                    "error": (
                        "commission_plan, service_type "
                        "and amount are required."
                    )
                },
                status=status.HTTP_400_BAD_REQUEST,
            )

        from commission.models import CommissionPlan

        try:
            plan = CommissionPlan.objects.get(
                id=plan_id
            )
        except CommissionPlan.DoesNotExist:
            return Response(
                {"error": "Commission plan not found."},
                status=status.HTTP_404_NOT_FOUND,
            )

        from aeps.models import AEPSTransaction

        # Temporary object only for calculation
        tx = AEPSTransaction(
            service_type=int(service_type),
            amount=amount,
        )

        result = calculate_aeps_commission(
            tx,
            plan,
        )

        if not result["success"]:
            return Response(
                result,
                status=status.HTTP_404_NOT_FOUND,
            )

        slab = result["slab"]

        return Response({
            "success": True,
            "amount": str(amount),
            "slab": {
                "id": slab.id,
                "min_amount": str(slab.min_amount),
                "max_amount": str(slab.max_amount),
                "parent_percentage": str(
                    slab.max_commission_percentage
                ),
            },
            "total_commission": str(
                result["total_commission"]
            ),
            "distribution": {
                role: str(value)
                for role, value
                in result["distribution"].items()
            },
        })


class AEPSCommissionTransactionViewSet(
    viewsets.ReadOnlyModelViewSet
):

    permission_classes = [IsAuthenticated]

    serializer_class = AEPSCommissionTransactionSerializer

    queryset = (
        AEPSCommissionTransaction.objects
        .select_related(
            "aeps_transaction",
            "commission_plan",
            "commission_slab",
            "user",
            "retailer_user",
        )
        .all()
    )

    def get_queryset(self):

        qs = super().get_queryset()

        user = self.request.user

        if user.role == "retailer":
            return qs.filter(
                user=user
            )

        if user.role in [
            "dealer",
            "master",
            "admin",
            "superadmin",
        ]:
            return qs

        return qs.none()


class AEPSWalletViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=["get"])
    def balance(self, request):
        wallet, _ = AEPSWallet.objects.get_or_create(user=request.user)
        serializer = AEPSWalletSerializer(wallet)
        return Response({"success": True, **serializer.data})

    @action(detail=False, methods=["get"])
    def transactions(self, request):
        wallet, _ = AEPSWallet.objects.get_or_create(user=request.user)
        qs = wallet.transactions.all()[:100]
        serializer = AEPSWalletTransactionSerializer(qs, many=True)
        return Response({"success": True, "results": serializer.data})




class AEPSSettlementChargeViewSet(viewsets.ModelViewSet):
    permission_classes = [IsAuthenticated]
    serializer_class = AEPSSettlementChargeSerializer
    queryset = AEPSSettlementCharge.objects.all()

    def check_write_permission(self):
        role = getattr(self.request.user, "role", "retailer")
        if ROLE_LEVEL.get(role, 0) < 4:
            raise PermissionDenied("Only Admin, Superadmin or higher roles can manage settlement charges.")

    def perform_create(self, serializer):
        self.check_write_permission()
        serializer.save()

    def perform_update(self, serializer):
        self.check_write_permission()
        serializer.save()

    def perform_destroy(self, instance):
        self.check_write_permission()
        instance.delete()

    @action(detail=False, methods=["get"], url_path="preview")
    def preview(self, request):
        amount = request.query_params.get("amount")
        if not amount:
            return Response({"error": "amount is required."}, status=status.HTTP_400_BAD_REQUEST)

        slab = get_settlement_charge_slab(amount)
        if not slab:
            return Response({"error": "No slab configured for this amount."}, status=status.HTTP_404_NOT_FOUND)

        return Response({
            "success": True,
            "amount": amount,
            "charge_amount": str(slab.charge_amount),
            "gst_percentage": str(slab.gst_percentage),
            "gst_amount": str(slab.gst_amount),
            "total_charge": str(slab.total_charge),
        })