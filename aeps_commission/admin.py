from django.contrib import admin

from .models import (
    AEPSCommissionSlab,
    AEPSCommissionTransaction,
)


@admin.register(AEPSCommissionSlab)
class AEPSCommissionSlabAdmin(admin.ModelAdmin):
    list_display = (
        "commission_plan",
        "service_type",
        "min_amount",
        "max_amount",
        "max_commission_percentage",
        "admin_commission",
        "master_commission",
        "dealer_commission",
        "retailer_commission",
        "is_active",
        "created_at",
    )

    list_filter = (
        "commission_plan",
        "service_type",
        "is_active",
    )

    search_fields = (
        "commission_plan__name",
    )

    readonly_fields = (
        "created_at",
        "updated_at",
        "superadmin_commission",
    )


@admin.register(AEPSCommissionTransaction)
class AEPSCommissionTransactionAdmin(admin.ModelAdmin):
    list_display = (
        "aeps_transaction",
        "commission_slab",
        "commission_plan",
        "user",
        "retailer_user",
        "role",
        "transaction_amount",
        "commission_percentage",
        "commission_amount",
    )

    list_filter = (
        "role",
        "commission_plan",
    )

    search_fields = (
        "user__username",
        "retailer_user__username",
    )

    readonly_fields = (
        "aeps_transaction",
        "commission_slab",
        "commission_plan",
        "user",
        "retailer_user",
        "role",
        "transaction_amount",
        "commission_percentage",
        "commission_amount",
    )