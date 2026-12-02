from decimal import Decimal

from django.conf import settings
from django.core.validators import (
    MinValueValidator,
    MaxValueValidator,
)
from django.db import models


class AEPSCommissionSlab(models.Model):
    """
    AEPS Commission configuration.

    One slab is identified by:

        Commission Plan
        + Service Type
        + Amount Range

    Example:

        Plan: Default
        Service: Cash Withdrawal
        Amount: ₹100 - ₹3,000
        Parent Commission: 0.40%

        Admin: 0.20%
        Master: 0.05%
        Dealer: 0.05%
        Retailer: 0.10%

        Total: 0.40%
    """

    SERVICE_TYPE_CHOICES = (
        (2, "Cash Withdrawal"),
        (3, "Balance Inquiry"),
        (4, "Mini Statement"),
        (5, "Aadhaar Pay"),
    )

    # ---------------------------------------------------------
    # COMMISSION PLAN
    # ---------------------------------------------------------

    commission_plan = models.ForeignKey(
      "commission.CommissionPlan",
      on_delete=models.CASCADE,
      related_name="aeps_settlement_charge_slabs",
      null=True,
      blank=True,
     )
    
    # ---------------------------------------------------------
    # AEPS SERVICE TYPE
    # ---------------------------------------------------------

    service_type = models.PositiveSmallIntegerField(
        choices=SERVICE_TYPE_CHOICES
    )

    # ---------------------------------------------------------
    # AMOUNT SLAB
    # ---------------------------------------------------------

    min_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0"))
        ],
    )

    max_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0"))
        ],
    )

    # ---------------------------------------------------------
    # PARENT COMMISSION LIMIT
    # ---------------------------------------------------------

    max_commission_percentage = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
        help_text=(
            "Maximum total commission percentage available "
            "for distribution among all roles."
        ),
    )

    # ---------------------------------------------------------
    # ROLE-WISE COMMISSION
    #
    # These are percentages of the transaction amount.
    # Their total cannot exceed max_commission_percentage.
    # ---------------------------------------------------------

    admin_commission = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=Decimal("0"),
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
    )

    master_commission = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=Decimal("0"),
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
    )

    dealer_commission = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=Decimal("0"),
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
    )

    retailer_commission = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=Decimal("0"),
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
    )

    # 👇 YAHAN ADD KARNA HAI
    @property
    def admin_commission_auto(self):
        return self.max_commission_percentage - (
            self.master_commission +
            self.dealer_commission +
            self.retailer_commission
        )

    # ---------------------------------------------------------
    # STATUS
    # ---------------------------------------------------------

    is_active = models.BooleanField(
        default=True
    )

    # ---------------------------------------------------------
    # AUDIT
    # ---------------------------------------------------------

    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="created_aeps_commission_slabs",
    )

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    updated_at = models.DateTimeField(
        auto_now=True
    )

    # ---------------------------------------------------------
    # META
    # ---------------------------------------------------------

    class Meta:
        # IMPORTANT:
        # Existing empty AEPS commission table has this name.
        db_table = "aeps_commission_slabs"

        ordering = [
            "commission_plan",
            "service_type",
            "min_amount",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "commission_plan",
                    "service_type",
                    "min_amount",
                    "max_amount",
                ],
                name="unique_aeps_plan_service_slab",
            ),
        ]

    # ---------------------------------------------------------
    # STRING
    # ---------------------------------------------------------

    def __str__(self):
        return (
            f"{self.commission_plan.name} - "
            f"{self.get_service_type_display()} - "
            f"₹{self.min_amount}-₹{self.max_amount}"
        )

    # ---------------------------------------------------------
    # TOTAL ROLE COMMISSION
    # ---------------------------------------------------------

    @property
    def total_role_commission(self):
        """
        Total percentage assigned to:

        Admin
        + Master
        + Dealer
        + Retailer
        """

        return (
            self.admin_commission
            + self.master_commission
            + self.dealer_commission
            + self.retailer_commission
        )

    # ---------------------------------------------------------
    # SUPERADMIN REMAINING COMMISSION
    # ---------------------------------------------------------

    @property
    def superadmin_commission(self):
        remaining = Decimal("100") - self.total_role_commission
        return max(remaining, Decimal("0"))

    # ---------------------------------------------------------
    # VALIDATION
    # ---------------------------------------------------------

    def clean(self):
        from django.core.exceptions import ValidationError

        if self.max_amount < self.min_amount:
            raise ValidationError({
                "max_amount": (
                    "Maximum amount must be greater than "
                    "or equal to minimum amount."
                )
            })

        if self.total_role_commission > Decimal("100"):
            raise ValidationError({
                "master_commission": (
                    "Total role commission (master + dealer + retailer) "
                    "cannot exceed 100%."
                )
            })

    # ---------------------------------------------------------
    # PARENT COMMISSION CALCULATION
    # ---------------------------------------------------------

    def calculate_commission(
        self,
        transaction_amount=None,
      ):
        """
        Ab ye amount-based % nahi hai — slab ka
        `max_commission_percentage` field ab fixed ₹ pool hai
        (range match hone par yehi value 100% commission maana jata hai).
        transaction_amount sirf backward-compatibility ke liye
        signature mein hai, calculation mein use nahi hota.
        """
        return Decimal(str(self.max_commission_percentage))

    # ---------------------------------------------------------
    # ROLE-WISE COMMISSION CALCULATION
    # ---------------------------------------------------------

    def calculate_role_amounts(self, transaction_amount):

      amount = Decimal(str(transaction_amount))

    # 🔥 STEP 1: parent ₹ commission
      total_commission = (
        amount * self.max_commission_percentage / Decimal("100")
      )

    # 🔥 STEP 2: total percentage (should be 100)
      total_percentage = (
        self.admin_commission +
        self.master_commission +
        self.dealer_commission +
        self.retailer_commission +
        self.superadmin_commission
      )

      if total_percentage == 0:
        return {}

    # 🔥 STEP 3: distribute on pool
      return {
        "admin": (total_commission * self.admin_commission / total_percentage),
        "master": (total_commission * self.master_commission / total_percentage),
        "dealer": (total_commission * self.dealer_commission / total_percentage),
        "retailer": (total_commission * self.retailer_commission / total_percentage),
        "superadmin": (total_commission * self.superadmin_commission / total_percentage),
      }


class AEPSCommissionTransaction(models.Model):
    """
    Immutable/auditable AEPS commission payout record.

    One successful AEPS transaction can generate
    multiple records:

        Retailer
        Dealer
        Master
        Admin
        Superadmin
    """

    # ---------------------------------------------------------
    # STATUS
    # ---------------------------------------------------------

    STATUS_CHOICES = (
        ("success", "Success"),
        ("failed", "Failed"),
        ("reversed", "Reversed"),
    )

    # ---------------------------------------------------------
    # ROLE
    # ---------------------------------------------------------

    ROLE_CHOICES = (
        ("retailer", "Retailer"),
        ("dealer", "Dealer"),
        ("master", "Master"),
        ("admin", "Admin"),
        ("superadmin", "Superadmin"),
    )

    # ---------------------------------------------------------
    # AEPS TRANSACTION
    # ---------------------------------------------------------

    aeps_transaction = models.ForeignKey(
        "aeps.AEPSTransaction",
        on_delete=models.PROTECT,
        related_name="commission_transactions",
    )

    # ---------------------------------------------------------
    # COMMISSION SLAB
    # ---------------------------------------------------------

    commission_slab = models.ForeignKey(
        AEPSCommissionSlab,
        on_delete=models.PROTECT,
        related_name="commission_transactions",
    )

    # ---------------------------------------------------------
    # COMMISSION PLAN
    #
    # Store the plan directly as snapshot/reference.
    # ---------------------------------------------------------

    commission_plan = models.ForeignKey(
        "commission.CommissionPlan",
        on_delete=models.PROTECT,
        related_name="aeps_commission_transactions",
    )

    # ---------------------------------------------------------
    # COMMISSION RECEIVER
    # ---------------------------------------------------------

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="aeps_commission_transactions",
    )

    # ---------------------------------------------------------
    # ORIGINAL RETAILER
    # ---------------------------------------------------------

    retailer_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="aeps_generated_commissions",
    )

    # ---------------------------------------------------------
    # ROLE
    # ---------------------------------------------------------

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES,
    )

    # ---------------------------------------------------------
    # TRANSACTION AMOUNT
    # ---------------------------------------------------------

    transaction_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
    )

    # ---------------------------------------------------------
    # COMMISSION PERCENTAGE
    # ---------------------------------------------------------

    commission_percentage = models.DecimalField(
        max_digits=7,
        decimal_places=4,
    )

    # ---------------------------------------------------------
    # ACTUAL COMMISSION AMOUNT
    # ---------------------------------------------------------

    commission_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
    )

    # ---------------------------------------------------------
    # STATUS
    # ---------------------------------------------------------

    status = models.CharField(
        max_length=20,
        choices=STATUS_CHOICES,
        default="success",
    )

    # ---------------------------------------------------------
    # CREATED
    # ---------------------------------------------------------

    created_at = models.DateTimeField(
        auto_now_add=True
    )

    # ---------------------------------------------------------
    # META
    # ---------------------------------------------------------

    class Meta:
        ordering = [
            "-created_at"
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "aeps_transaction",
                    "user",
                    "role",
                ],
                name="unique_aeps_commission_payout",
            ),
        ]

        indexes = [
            models.Index(
                fields=[
                    "user",
                    "-created_at",
                ],
                name="aeps_comm_user_date_idx",
            ),
            models.Index(
                fields=[
                    "retailer_user",
                    "-created_at",
                ],
                name="aeps_comm_retailer_date_idx",
            ),
            models.Index(
                fields=[
                    "role",
                    "-created_at",
                ],
                name="aeps_comm_role_date_idx",
            ),
            models.Index(
                fields=[
                    "status",
                    "-created_at",
                ],
                name="aeps_comm_status_date_idx",
            ),
        ]

    # ---------------------------------------------------------
    # STRING
    # ---------------------------------------------------------

    def __str__(self):
        return (
            f"AEPS Commission "
            f"{self.aeps_transaction.client_ref_id} "
            f"{self.role} "
            f"₹{self.commission_amount}"
        )


    def calculate_commission(self, amount):
      return (self.max_commission_percentage / Decimal("100")) * amount



class AEPSWallet(models.Model):
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="aeps_wallet",
    )
    balance = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        default=Decimal("0.00"),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "aeps_wallets"

    def __str__(self):
        return f"{self.user} - AEPS Wallet - ₹{self.balance}"


class AEPSWalletTransaction(models.Model):
    TRANSACTION_TYPE_CHOICES = (
        ("credit", "Credit"),
        ("debit", "Debit"),
    )

    CATEGORY_CHOICES = (
        ("withdrawal_settlement", "Cash Withdrawal Settlement"),
        ("commission", "Commission"),
        ("adjustment", "Manual Adjustment"),
        ("settlement_charge", "Eko Settlement Fee"),
        ("settlement_surcharge", "Settlement Surcharge"),
        ("settlement_surcharge_revenue", "Settlement Surcharge Revenue"),
    )

    wallet = models.ForeignKey(
        AEPSWallet,
        on_delete=models.CASCADE,
        related_name="transactions",
    )
    aeps_transaction = models.ForeignKey(
        "aeps.AEPSTransaction",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="wallet_transactions",
    )
    transaction_type = models.CharField(max_length=10, choices=TRANSACTION_TYPE_CHOICES)
    category = models.CharField(max_length=30, choices=CATEGORY_CHOICES)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    opening_balance = models.DecimalField(max_digits=12, decimal_places=2)
    closing_balance = models.DecimalField(max_digits=12, decimal_places=2)
    description = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "aeps_wallet_transactions"
        ordering = ["-created_at"]

    def __str__(self):
        return f"{self.wallet.user} {self.transaction_type} ₹{self.amount} ({self.category})"



class AEPSSettlementCharge(models.Model):
    """
    AEPS Fund Settlement par fixed charge + GST.
    """

    commission_plan = models.ForeignKey(
        "commission.CommissionPlan",
        on_delete=models.CASCADE,
        related_name="aeps_settlement_charges",
    )

    surcharge_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        default=Decimal("0.00"),
        help_text=(
            "Extra charge admin adds on top of Eko's fee "
            "— this is the distribution pool"
        ),
    )

    surcharge_gst_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("0.00"),
    )

    min_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0"))
        ],
    )

    max_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[
            MinValueValidator(Decimal("0"))
        ],
    )

    charge_amount = models.DecimalField(
        max_digits=10,
        decimal_places=2,
        help_text=(
            "Base charge before GST — "
            "Eko's actual settlement fee"
        ),
    )

    gst_percentage = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=Decimal("18.00"),
    )

    admin_commission = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=Decimal("0"),
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
    )

    master_commission = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=Decimal("0"),
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
    )

    dealer_commission = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=Decimal("0"),
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
    )

    retailer_commission = models.DecimalField(
        max_digits=7,
        decimal_places=4,
        default=Decimal("0"),
        validators=[
            MinValueValidator(Decimal("0")),
            MaxValueValidator(Decimal("100")),
        ],
    )

    is_active = models.BooleanField(default=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        db_table = "aeps_settlement_charges"

        ordering = [
            "commission_plan",
            "min_amount",
        ]

        constraints = [
            models.UniqueConstraint(
                fields=[
                    "commission_plan",
                    "min_amount",
                    "max_amount",
                ],
                name="unique_settlement_charge_plan_range",
            ),
        ]

    def __str__(self):
        return (
            f"{self.commission_plan.name} - "
            f"₹{self.min_amount}-₹{self.max_amount} → "
            f"₹{self.charge_amount} + "
            f"{self.gst_percentage}% GST"
        )

    @property
    def gst_amount(self):
        return (
            self.charge_amount
            * self.gst_percentage
            / Decimal("100")
        ).quantize(Decimal("0.01"))

    @property
    def total_charge(self):
        return (
            self.charge_amount + self.gst_amount
        ).quantize(Decimal("0.01"))

    @property
    def total_role_commission(self):
        return (
            self.admin_commission
            + self.master_commission
            + self.dealer_commission
            + self.retailer_commission
        )

    @property
    def superadmin_commission(self):
        remaining = (
            Decimal("100")
            - self.total_role_commission
        )
        return max(remaining, Decimal("0"))

    @property
    def surcharge_gst_amount(self):
        return (
            self.surcharge_amount
            * self.surcharge_gst_percentage
            / Decimal("100")
        ).quantize(Decimal("0.01"))

    @property
    def total_surcharge(self):
        return (
            self.surcharge_amount
            + self.surcharge_gst_amount
        ).quantize(Decimal("0.01"))

    @property
    def total_deduction(self):
        return (
            self.total_charge
            + self.total_surcharge
        ).quantize(Decimal("0.01"))