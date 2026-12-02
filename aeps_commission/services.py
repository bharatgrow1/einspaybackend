from decimal import Decimal, ROUND_HALF_UP

from django.db import transaction
from django.db.models import Q

from users.models import User, Wallet, Transaction

from aeps.models import AEPSTransaction

from .models import AEPSCommissionSlab
from .models import AEPSCommissionSlab, AEPSWallet, AEPSWalletTransaction, AEPSSettlementCharge


ROLE_ORDER = [
    "retailer",
    "dealer",
    "master",
    "admin",
    "superadmin",
]


def money(value):
    return Decimal(str(value)).quantize(
        Decimal("0.01"),
        rounding=ROUND_HALF_UP,
    )


def get_commission_slab(
    commission_plan,
    service_type,
    amount,
):
    """
    Find active slab for plan + service + amount.
    """

    amount = Decimal(str(amount))

    return (
        AEPSCommissionSlab.objects
        .select_for_update()
        .filter(
            commission_plan=commission_plan,
            service_type=service_type,
            min_amount__lte=amount,
            max_amount__gte=amount,
            is_active=True,
        )
        .first()
    )


def get_user_hierarchy(retailer_user):
    """
    retailer
       ↓
    dealer
       ↓
    master
       ↓
    admin
       ↓
    superadmin
    """

    hierarchy = {
        "retailer": None,
        "dealer": None,
        "master": None,
        "admin": None,
        "superadmin": None,
    }

    current = retailer_user

    visited = set()

    while current and current.id not in visited:

        visited.add(current.id)

        role = getattr(current, "role", None)

        if role in hierarchy and hierarchy[role] is None:
            hierarchy[role] = current

        # Real hierarchy is parent_user (retailer -> dealer -> master -> admin);
        # created_by skipped dealer/master when an admin created the retailer.
        current = getattr(current, "parent_user", None) or getattr(current, "created_by", None)

    # Fallback superadmin
    if not hierarchy["superadmin"]:
        hierarchy["superadmin"] = (
            User.objects
            .filter(
                role="superadmin",
                is_active=True,
            )
            .first()
        )

    return hierarchy


def calculate_aeps_commission(
    transaction,
    commission_plan,
):
    """
    Only calculates.
    Does not credit wallets.
    """

    slab = get_commission_slab(
        commission_plan=commission_plan,
        service_type=transaction.service_type,
        amount=transaction.amount,
    )

    if not slab:
        return {
            "success": False,
            "message": "No AEPS commission slab configured.",
            "slab": None,
            "distribution": {},
            "total_commission": Decimal("0"),
        }

    # 🔥 total commission निकालो
    total_commission = slab.calculate_commission(
      transaction.amount
    )

# 🔥 distribution based on total commission
    distribution = calculate_role_distribution(
      slab,
      total_commission
    )

    total = sum(
        distribution.values(),
        Decimal("0"),
    )

    parent_limit = money(
        slab.calculate_commission(transaction.amount)
    )

    total = money(total)

    if total > parent_limit:
        raise ValueError(
            "Calculated commission exceeds slab parent limit."
        )

    return {
        "success": True,
        "message": "AEPS commission calculated successfully.",
        "slab": slab,
        "distribution": distribution,
        "total_commission": total,
        "parent_limit": parent_limit,
    }


@transaction.atomic
def process_aeps_commission(aeps_transaction):
    if aeps_transaction.tx_status != 0:
        return False, "AEPS transaction is not successful.", []

    from .models import AEPSCommissionTransaction

    if AEPSCommissionTransaction.objects.filter(
        aeps_transaction=aeps_transaction
    ).exists():
        return (
            True,
            "AEPS commission already processed.",
            list(
                AEPSCommissionTransaction.objects.filter(
                    aeps_transaction=aeps_transaction
                ).values("user_id", "role", "commission_amount")
            ),
        )

    retailer_user = aeps_transaction.user

    if not retailer_user:
        return False, "AEPS transaction user is missing.", []

    # 🔥 STEP 1: withdrawal amount retailer ke AEPS wallet me credit
    credit_aeps_wallet(
        user=retailer_user,
        amount=aeps_transaction.amount,
        category="withdrawal_settlement",
        aeps_transaction=aeps_transaction,
        description=f"AEPS {aeps_transaction.get_service_type_display()} settlement",
    )

    try:
        user_plan = retailer_user.commission_plan
    except Exception:
        return False, "No commission plan assigned to user.", []

    if not user_plan.is_active:
        return False, "User commission plan is inactive.", []

    commission_plan = user_plan.commission_plan

    calculation = calculate_aeps_commission(
        transaction=aeps_transaction,
        commission_plan=commission_plan,
    )

    if not calculation["success"]:
        return False, calculation["message"], []

    slab = calculation["slab"]
    distribution = calculation["distribution"]

    hierarchy = get_user_hierarchy(retailer_user)

    payouts = []

    for role in ROLE_ORDER:
        amount = money(distribution.get(role, Decimal("0")))
        recipient = hierarchy.get(role)

        if not recipient or amount <= 0:
            continue

        # 🔥 STEP 2: commission share role ke AEPS wallet me credit
        wallet_tx = credit_aeps_wallet(
            user=recipient,
            amount=amount,
            category="commission",
            aeps_transaction=aeps_transaction,
            description=(
                f"AEPS commission - "
                f"{aeps_transaction.get_service_type_display()} - {role}"
            ),
        )

        payout = AEPSCommissionTransaction.objects.create(
            aeps_transaction=aeps_transaction,
            commission_slab=slab,
            commission_plan=commission_plan,
            user=recipient,
            retailer_user=retailer_user,
            role=role,
            transaction_amount=aeps_transaction.amount,
            commission_percentage=getattr(
                slab,
                f"{role}_commission",
                slab.superadmin_commission if role == "superadmin" else Decimal("0"),
            ),
            commission_amount=amount,
            status="success",
        )

        payouts.append({
            "id": payout.id,
            "user_id": recipient.id,
            "role": role,
            "amount": str(amount),
            "opening_balance": str(wallet_tx.opening_balance),
            "closing_balance": str(wallet_tx.closing_balance),
        })

    total_paid = sum((Decimal(str(item["amount"])) for item in payouts), Decimal("0"))
    aeps_transaction.commission = money(total_paid)
    aeps_transaction.save(update_fields=["commission", "updated_at"])

    return True, "AEPS commission processed successfully.", payouts

def calculate_role_distribution(slab, total_commission):
    """
    total_commission = 100%
    roles get % of this
    """

    total_commission = money(total_commission)

    distribution = {}

    for role in ROLE_ORDER:
        if role == "superadmin":
            continue

        percent = getattr(
            slab,
            f"{role}_commission",
            Decimal("0")
        )

        distribution[role] = money((percent / Decimal("100")) * total_commission)

    # Superadmin gets the rest (its % plus rounding remainder) so the shares
    # never exceed the slab pool - otherwise calculate_aeps_commission raises
    # and rolls back the whole withdrawal credit.
    distribution["superadmin"] = max(
        total_commission - sum(distribution.values(), Decimal("0")),
        Decimal("0"),
    )

    return distribution



def credit_aeps_wallet(user, amount, category, aeps_transaction=None, description=""):
    amount = money(amount)

    if amount <= 0:
        return None

    wallet, _ = AEPSWallet.objects.get_or_create(user=user)
    wallet = AEPSWallet.objects.select_for_update().get(pk=wallet.pk)

    opening_balance = wallet.balance
    wallet.balance = money(wallet.balance + amount)
    wallet.save(update_fields=["balance", "updated_at"])

    return AEPSWalletTransaction.objects.create(
        wallet=wallet,
        aeps_transaction=aeps_transaction,
        transaction_type="credit",
        category=category,
        amount=amount,
        opening_balance=opening_balance,
        closing_balance=wallet.balance,
        description=description,
    )


def debit_aeps_wallet(user, amount, category, aeps_transaction=None, description=""):
    amount = money(amount)
    if amount <= 0:
        return None

    wallet, _ = AEPSWallet.objects.get_or_create(user=user)
    wallet = AEPSWallet.objects.select_for_update().get(pk=wallet.pk)

    if wallet.balance < amount:
        raise ValueError("Insufficient AEPS wallet balance for this deduction.")

    opening_balance = wallet.balance
    wallet.balance = money(wallet.balance - amount)
    wallet.save(update_fields=["balance", "updated_at"])

    return AEPSWalletTransaction.objects.create(
        wallet=wallet,
        aeps_transaction=aeps_transaction,
        transaction_type="debit",
        category=category,
        amount=amount,
        opening_balance=opening_balance,
        closing_balance=wallet.balance,
        description=description,
    )


def get_settlement_charge_slab(amount, commission_plan):
    amount = Decimal(str(amount))
    return AEPSSettlementCharge.objects.filter(
        commission_plan=commission_plan,
        min_amount__lte=amount,
        max_amount__gte=amount,
        is_active=True,
    ).first()


@transaction.atomic
def process_settlement_deduction(user, settlement_amount):
    settlement_amount = money(settlement_amount)

    try:
        user_plan = user.commission_plan
    except Exception:
        return False, "No commission plan assigned to user.", None

    if not user_plan.is_active:
        return False, "User commission plan is inactive.", None

    commission_plan = user_plan.commission_plan

    slab = get_settlement_charge_slab(amount=settlement_amount, commission_plan=commission_plan)
    if not slab:
        return False, "No settlement charge slab configured for this plan/amount.", None

    eko_fee = slab.total_charge          # ₹5 + GST — Eko ka real fee, distribute nahi hota
    surcharge = slab.total_surcharge     # ₹3 (+ GST agar set ho) — admin ka pool, distribute hoga

    # 1) settlement amount deduct — bank ko jayega
    debit_aeps_wallet(
        user=user,
        amount=settlement_amount,
        category="withdrawal_settlement",
        description=f"AEPS fund settlement of ₹{settlement_amount} to bank",
    )

    # 2) Eko ka fee deduct — pure cost, kisi ko credit nahi
    if eko_fee > 0:
        debit_aeps_wallet(
            user=user,
            amount=eko_fee,
            category="settlement_charge",
            description=f"Eko settlement fee (₹{slab.charge_amount} + {slab.gst_percentage}% GST)",
        )

    # 3) Surcharge deduct + hierarchy mein distribute
    payouts = []
    surcharge_debit_tx = None

    if surcharge > 0:
        surcharge_debit_tx = debit_aeps_wallet(
            user=user,
            amount=surcharge,
            category="settlement_surcharge",
            description=f"Settlement surcharge (₹{slab.surcharge_amount} + {slab.surcharge_gst_percentage}% GST)",
        )

        distribution = {
            "admin": (slab.admin_commission / Decimal("100")) * surcharge,
            "master": (slab.master_commission / Decimal("100")) * surcharge,
            "dealer": (slab.dealer_commission / Decimal("100")) * surcharge,
            "retailer": (slab.retailer_commission / Decimal("100")) * surcharge,
            "superadmin": (slab.superadmin_commission / Decimal("100")) * surcharge,
        }

        hierarchy = get_user_hierarchy(user)

        for role in ROLE_ORDER:
            amount = money(distribution.get(role, Decimal("0")))
            recipient = hierarchy.get(role)

            if not recipient or amount <= 0:
                continue

            wallet_tx = credit_aeps_wallet(
                user=recipient,
                amount=amount,
                category="settlement_surcharge_revenue",
                description=f"Settlement surcharge share ({role}) from {user}",
            )

            payouts.append({
                "user_id": recipient.id,
                "role": role,
                "amount": str(amount),
                "closing_balance": str(wallet_tx.closing_balance),
            })

    total_deducted = money(settlement_amount + eko_fee + surcharge)

    return True, "Settlement processed successfully.", {
        "settlement_amount": str(settlement_amount),
        "eko_fee": str(eko_fee),
        "surcharge": str(surcharge),
        "total_deducted": str(total_deducted),
        "closing_balance": str(
            (surcharge_debit_tx or debit_aeps_wallet.__self__).closing_balance
            if surcharge_debit_tx else "see wallet balance API"
        ),
        "distribution": payouts,
    }