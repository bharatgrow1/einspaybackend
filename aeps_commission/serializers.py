from decimal import Decimal

from rest_framework import serializers

from .models import AEPSCommissionSlab

from .models import (
    AEPSCommissionTransaction,
    AEPSCommissionSlab,
)

from .models import AEPSWallet, AEPSWalletTransaction
from .models import AEPSSettlementCharge




class AEPSCommissionSlabSerializer(serializers.ModelSerializer):

    plan_name = serializers.CharField(
        source="commission_plan.name",
        read_only=True,
    )

    service_type_name = serializers.CharField(
        source="get_service_type_display",
        read_only=True,
    )

    total_role_commission = serializers.DecimalField(
        max_digits=10,
        decimal_places=4,
        read_only=True,
    )

    superadmin_commission = serializers.DecimalField(
        max_digits=10,
        decimal_places=4,
        read_only=True,
    )

    class Meta:
        model = AEPSCommissionSlab

        fields = [
            "id",

            "commission_plan",
            "plan_name",

            "service_type",
            "service_type_name",

            "min_amount",
            "max_amount",

            "max_commission_percentage",

            "admin_commission",
            "master_commission",
            "dealer_commission",
            "retailer_commission",

            "total_role_commission",
            "superadmin_commission",

            "is_active",

            "created_at",
            "updated_at",
        ]

        read_only_fields = [
            "id",
            "plan_name",
            "service_type_name",
            "total_role_commission",
            "superadmin_commission",
            "created_at",
            "updated_at",
        ]

    def validate(self, attrs):

        min_amount = attrs.get(
            "min_amount",
            getattr(self.instance, "min_amount", None),
        )

        max_amount = attrs.get(
            "max_amount",
            getattr(self.instance, "max_amount", None),
        )

        parent = attrs.get(
            "max_commission_percentage",
            getattr(
                self.instance,
                "max_commission_percentage",
                Decimal("0"),
            ),
        )

        admin = attrs.get(
            "admin_commission",
            getattr(self.instance, "admin_commission", Decimal("0")),
        )

        master = attrs.get(
            "master_commission",
            getattr(self.instance, "master_commission", Decimal("0")),
        )

        dealer = attrs.get(
            "dealer_commission",
            getattr(self.instance, "dealer_commission", Decimal("0")),
        )

        retailer = attrs.get(
            "retailer_commission",
            getattr(
                self.instance,
                "retailer_commission",
                Decimal("0"),
            ),
        )

        if max_amount < min_amount:
            raise serializers.ValidationError({
                "max_amount": "max_amount must be greater than min_amount."
            })

        # master + dealer + retailer — ye ab fixed ₹ pool (max_commission_percentage)
        # ka % hai, transaction amount ka nahi. Sum 100% se zyada nahi ho sakta.
        distributed = master + dealer + retailer

        if distributed > Decimal("100"):
            raise serializers.ValidationError({
                "commission": (
                    f"Distributed commission {distributed}% "
                    f"cannot exceed 100% of the commission pool."
                )
            })

        attrs["admin_commission"] = Decimal("100") - distributed

        # Check overlapping slabs
        plan = attrs.get(
            "commission_plan",
            getattr(self.instance, "commission_plan", None),
        )

        service_type = attrs.get(
            "service_type",
            getattr(self.instance, "service_type", None),
        )

        qs = AEPSCommissionSlab.objects.filter(
            commission_plan=plan,
            service_type=service_type,
            is_active=True,
            min_amount__lte=max_amount,
            max_amount__gte=min_amount,
        )

        if self.instance:
            qs = qs.exclude(id=self.instance.id)

        if qs.exists():
            raise serializers.ValidationError({
                "amount_range": (
                    "This amount range overlaps with an existing "
                    "commission slab for this plan and service type."
                )
            })

        return attrs



class AEPSCommissionTransactionSerializer(
    serializers.ModelSerializer
):

    service_type_name = serializers.CharField(
        source="aeps_transaction.get_service_type_display",
        read_only=True,
    )

    client_ref_id = serializers.CharField(
        source="aeps_transaction.client_ref_id",
        read_only=True,
    )

    class Meta:
        model = AEPSCommissionTransaction

        fields = [
            "id",
            "aeps_transaction",
            "client_ref_id",
            "commission_plan",
            "commission_slab",
            "user",
            "retailer_user",
            "role",
            "service_type_name",
            "transaction_amount",
            "commission_percentage",
            "commission_amount",
            "status",
            "created_at",
        ]


class AEPSWalletSerializer(serializers.ModelSerializer):
    class Meta:
        model = AEPSWallet
        fields = ["id", "user", "balance", "updated_at"]
        read_only_fields = fields


class AEPSWalletTransactionSerializer(serializers.ModelSerializer):
    class Meta:
        model = AEPSWalletTransaction
        fields = [
            "id", "wallet", "aeps_transaction", "transaction_type",
            "category", "amount", "opening_balance", "closing_balance",
            "description", "created_at",
        ]
        read_only_fields = fields



class AEPSSettlementChargeSerializer(serializers.ModelSerializer):
    # gst_amount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    # total_charge = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    # superadmin_commission = serializers.DecimalField(max_digits=10, decimal_places=4, read_only=True)
    plan_name = serializers.CharField(source="commission_plan.name", read_only=True)
    gst_amount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    total_charge = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    surcharge_gst_amount = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    total_surcharge = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    total_deduction = serializers.DecimalField(max_digits=10, decimal_places=2, read_only=True)
    superadmin_commission = serializers.DecimalField(max_digits=10, decimal_places=4, read_only=True)
    
    class Meta:
        model = AEPSSettlementCharge
        fields = [
            "id", "commission_plan", "plan_name",
            "min_amount", "max_amount",
            "charge_amount", "gst_percentage", "gst_amount", "total_charge",
            "surcharge_amount", "surcharge_gst_percentage", "surcharge_gst_amount", "total_surcharge",
            "total_deduction",
            "admin_commission", "master_commission", "dealer_commission", "retailer_commission",
            "superadmin_commission",
            "is_active", "created_at", "updated_at",
        ]
        read_only_fields = [
            "id", "plan_name", "gst_amount", "total_charge",
            "surcharge_gst_amount", "total_surcharge", "total_deduction",
            "admin_commission", "superadmin_commission", "created_at", "updated_at",
        ]

    def validate(self, attrs):
        min_amount = attrs.get("min_amount", getattr(self.instance, "min_amount", None))
        max_amount = attrs.get("max_amount", getattr(self.instance, "max_amount", None))

        if max_amount < min_amount:
            raise serializers.ValidationError({"max_amount": "max_amount must be >= min_amount."})

        master = attrs.get("master_commission", getattr(self.instance, "master_commission", Decimal("0")))
        dealer = attrs.get("dealer_commission", getattr(self.instance, "dealer_commission", Decimal("0")))
        retailer = attrs.get("retailer_commission", getattr(self.instance, "retailer_commission", Decimal("0")))

        distributed = master + dealer + retailer

        if distributed > Decimal("100"):
            raise serializers.ValidationError({
                "commission": (
                    f"Distributed commission {distributed}% "
                    f"cannot exceed 100% of the settlement charge pool."
                )
            })

        attrs["admin_commission"] = Decimal("100") - distributed

        plan = attrs.get(
          "commission_plan",
          getattr(self.instance, "commission_plan", None),
          )

        qs = AEPSSettlementCharge.objects.filter(
          commission_plan=plan,
          is_active=True,
          min_amount__lte=max_amount,
          max_amount__gte=min_amount,
         )
        if self.instance:
            qs = qs.exclude(id=self.instance.id)
        if qs.exists():
            raise serializers.ValidationError({
                "amount_range": "This range overlaps with an existing settlement charge slab."
            })

        return attrs