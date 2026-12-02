from django.db import models
from django.conf import settings


class AEPSMerchant(models.Model):
    user_code = models.CharField(max_length=20, unique=True)
    merchant_name = models.CharField(max_length=255)
    shop_name = models.CharField(max_length=255)
    mobile = models.CharField(max_length=15)
    email = models.EmailField()
    pan_number = models.CharField(max_length=10)
    address_line = models.TextField()
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    pincode = models.CharField(max_length=10)
    district = models.CharField(max_length=100, blank=True, null=True)
    area = models.CharField(max_length=100, blank=True, null=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.merchant_name} ({self.user_code})"


class AEPSTransaction(models.Model):
    SERVICE_TYPE_CHOICES = (
        (2, "Cash Withdrawal"),
        # (3, "Balance Inquiry"),
        (4, "Mini Statement"),
        
    )
    TX_STATUS_CHOICES = (
        (0, "Success"),
        (1, "Failed"),
        (2, "Pending"),
        (3, "Refund Pending"),
        (4, "Refunded"),
        (5, "Hold"),
    )

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="aeps_transactions",
    )
    user_code = models.CharField(max_length=20)
    client_ref_id = models.CharField(max_length=20, unique=True, blank=True)
    eko_tid = models.CharField(max_length=100, blank=True)
    bank_ref_num = models.CharField(max_length=100, blank=True)

    service_type = models.IntegerField(choices=SERVICE_TYPE_CHOICES)
    customer_id = models.CharField(max_length=15, blank=True)  # Aadhaar number or mobile number
    customer_name = models.CharField(max_length=255, blank=True)
    merchant_name = models.CharField(max_length=255, blank=True)
    
    bank_code = models.CharField(max_length=20)
    amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)

    tx_status = models.IntegerField(choices=TX_STATUS_CHOICES, default=2)

    aadhaar_masked = models.CharField(max_length=25, blank=True)
    commission = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    tds = models.DecimalField(max_digits=10, decimal_places=2, null=True, blank=True)
    customer_balance = models.CharField(max_length=50, blank=True)
    message = models.CharField(max_length=255, blank=True)  # 🔥 naya — "Message" column


    raw_response = models.JSONField(null=True, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"AEPS-{self.get_service_type_display()}-{self.client_ref_id}"


class AEPSBank(models.Model):
    bank_id = models.IntegerField(unique=True)
    bank_name = models.CharField(max_length=255)
    bank_code = models.CharField(max_length=20)

    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "aeps_banks"
        ordering = ["bank_name"]

    def __str__(self):
        return f"{self.bank_name} ({self.bank_code})"