from rest_framework import serializers
from .models import AEPSMerchant, AEPSTransaction, AEPSBank

class AEPSMerchantSerializer(serializers.ModelSerializer):
    class Meta:
        model = AEPSMerchant
        fields = '__all__'
        read_only_fields = ['user_code', 'created_at']


class OnboardMerchantSerializer(serializers.Serializer):
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    middle_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    mobile = serializers.CharField(max_length=15)
    email = serializers.EmailField()
    pan_number = serializers.CharField(max_length=10)
    shop_name = serializers.CharField(max_length=255)
    dob = serializers.DateField(format='%Y-%m-%d')

    address_line = serializers.CharField()
    city = serializers.CharField(max_length=100)
    state = serializers.CharField(max_length=100)
    pincode = serializers.CharField(max_length=10)
    district = serializers.CharField(max_length=100, required=False, allow_blank=True)
    area = serializers.CharField(max_length=100, required=False, allow_blank=True)



class AEPSActivationSerializer(serializers.Serializer):
    # user_code = serializers.CharField()
    shop_type = serializers.CharField()
    modelname = serializers.CharField()
    devicenumber = serializers.CharField()
    service_code = serializers.CharField(default="43", required=False)

    latlong = serializers.CharField()
    aadhar = serializers.CharField()
    account = serializers.CharField()
    ifsc = serializers.CharField()
    address_as_per_proof = serializers.JSONField()
    office_address = serializers.JSONField()

    pan_card = serializers.FileField()
    aadhar_front = serializers.FileField()
    aadhar_back = serializers.FileField()


class OTPRequestSerializer(serializers.Serializer):
    mobile = serializers.CharField(max_length=15)


class OTPVerifySerializer(serializers.Serializer):
    mobile = serializers.CharField(max_length=15)
    otp = serializers.CharField(max_length=10)

class EKYCBiometricSerializer(serializers.Serializer):
    user_code = serializers.CharField()
    customer_id = serializers.CharField()
    client_ref_id = serializers.CharField()
    latlong = serializers.CharField()
    reference_tid = serializers.CharField()
    otp_ref_id = serializers.CharField()
    bank_code = serializers.CharField()
    ekyc_flag = serializers.CharField(default="1")
    aadhar = serializers.CharField()
    piddata = serializers.CharField()


class UserServiceEnquirySerializer(serializers.Serializer):
    user_code = serializers.CharField()


class WalletBalanceSerializer(serializers.Serializer):
    customer_id_type = serializers.CharField()
    customer_id = serializers.CharField()
    user_code = serializers.CharField(required=False)


class MCCCategorySerializer(serializers.Serializer):
    user_code = serializers.CharField()


class StateRequestSerializer(serializers.Serializer):
    user_code = serializers.CharField()


# ---------------------------------------------------------------------------
# AePS Fingpay Transaction
# ---------------------------------------------------------------------------

class AEPSTransactionSerializer(serializers.Serializer):
    user_code = serializers.CharField()
    service_type = serializers.ChoiceField(choices=[2, 3, 4, 5])
    customer_id = serializers.CharField(max_length=15, help_text="Customer mobile number")
    bank_code = serializers.CharField(max_length=20)
    amount = serializers.IntegerField(min_value=int(0), default=0, help_text="Use 0 for balance/mini statement")
    aadhaar = serializers.CharField(help_text="RSA-encrypted, base64-encoded Aadhaar")
    piddata = serializers.CharField(help_text="XML PID data from biometric device")
    latlong = serializers.CharField(required=False, allow_blank=True, default="")
    source_ip = serializers.CharField(required=False, allow_blank=True, default="")
    pipe = serializers.IntegerField(required=False, default=0)
    notify_customer = serializers.IntegerField(required=False, default=0)
    client_ref_id = serializers.CharField(max_length=20, required=False, allow_blank=True)


class AEPSTransactionDetailSerializer(serializers.ModelSerializer):
    service_type_display = serializers.CharField(source="get_service_type_display", read_only=True)
    tx_status_display = serializers.CharField(source="get_tx_status_display", read_only=True)

    class Meta:
        model = AEPSTransaction
        fields = [
            "id", "user_code", "client_ref_id", "eko_tid", "bank_ref_num",
            "service_type", "service_type_display", "customer_id", "customer_name",
            "merchant_name", "bank_code", "amount", "tx_status", "tx_status_display",
            "aadhaar_masked", "commission", "tds", "customer_balance", "message",
            "created_at", "updated_at",
        ]


# ---------------------------------------------------------------------------
# Transaction Inquiry
# ---------------------------------------------------------------------------

class TransactionInquirySerializer(serializers.Serializer):
    transaction_ref = serializers.CharField(help_text="Eko TID or your client_ref_id")
    user_code = serializers.CharField()


# ---------------------------------------------------------------------------
# AePS Gateway Callback
# ---------------------------------------------------------------------------

class AEPSCallbackSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=["debit-hook", "eko-response"])
    detail = serializers.DictField()


# ---------------------------------------------------------------------------
# Fund Settlement
# ---------------------------------------------------------------------------

class SettlementAccountSerializer(serializers.Serializer):
    user_code = serializers.CharField()
    bank_id = serializers.IntegerField()
    ifsc = serializers.CharField(max_length=11)
    account = serializers.CharField(max_length=20)
    firm_name = serializers.CharField(max_length=255)
    poa_type = serializers.IntegerField(default=8, required=False)
    bank_statement_image = serializers.FileField(required=False)


class InitiateSettlementSerializer(serializers.Serializer):
    user_code = serializers.CharField()
    recipient_id = serializers.CharField(help_text="Recipient ID from settlement account list")
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)


class SettlementAccountsQuerySerializer(serializers.Serializer):
    user_code = serializers.CharField()



class EKYCOTPRequestSerializer(serializers.Serializer):
    # user_code = serializers.CharField()
    # customer_id = serializers.CharField(max_length=15)
    aadhar = serializers.CharField()
    latlong = serializers.CharField()

class EKYCOTPVerifySerializer(serializers.Serializer):
    # user_code = serializers.CharField()
    # customer_id = serializers.CharField()
    aadhar = serializers.CharField()
    otp = serializers.CharField(max_length=6)
    otp_ref_id = serializers.CharField()
    reference_tid = serializers.CharField()
    latlong = serializers.CharField()


class AEPSDailyAuthenticationSerializer(serializers.Serializer):
    # user_code = serializers.CharField()
    # customer_id = serializers.CharField()
    client_ref_id = serializers.CharField()
    latlong = serializers.CharField()
    bank_code = serializers.CharField()
    aadhar = serializers.CharField()
    piddata = serializers.CharField()

class AEPSTransactionSerializer(serializers.Serializer):
    service_type = serializers.IntegerField()
    # user_code = serializers.CharField()
    # customer_id = serializers.CharField()
    bank_code = serializers.CharField()
    amount = serializers.DecimalField(max_digits=10, decimal_places=2)
    client_ref_id = serializers.CharField()
    pipe = serializers.CharField()
    aadhar = serializers.CharField()
    notify_customer = serializers.CharField()
    piddata = serializers.CharField()
    latlong = serializers.CharField()
    # source_ip = serializers.CharField()
    customer_name = serializers.CharField(required=False, allow_blank=True, default="")  # 🔥 naya



class SettlementAccountSerializer(serializers.Serializer):
    # user_code = serializers.CharField()
    # bank_id = serializers.IntegerField()
    ifsc = serializers.CharField()
    account = serializers.CharField()
    service_code = serializers.CharField(default="39")


class AEPSBankSerializer(serializers.ModelSerializer):
    class Meta:
        model = AEPSBank
        fields = "__all__"


class SettlementRequestSerializer(serializers.Serializer):
    user_code = serializers.CharField(required=False)
    recipient_id = serializers.CharField(required=True)
    amount = serializers.DecimalField(max_digits=12, decimal_places=2)
    payment_mode = serializers.IntegerField(default=5)
    client_ref_id = serializers.CharField()
    service_code = serializers.CharField(default="39")
    ifsc = serializers.CharField(required=False, allow_blank=True, default="")  # 🔥 Bank column ke liye

class BalanceInquirySerializer(serializers.Serializer):
    # user_code = serializers.CharField()
    # customer_id = serializers.CharField()
    bank_code = serializers.CharField()
    aadhar = serializers.CharField()
    piddata = serializers.CharField()
    latlong = serializers.CharField()
    source_ip = serializers.CharField()
    client_ref_id = serializers.CharField()
    pipe = serializers.IntegerField(default=0)
    notify_customer = serializers.IntegerField(default=0)

class MiniStatementSerializer(serializers.Serializer):
    # user_code = serializers.CharField(required=True)
    # customer_id = serializers.CharField(required=True)
    bank_code = serializers.CharField(required=True)
    aadhar = serializers.CharField(required=True)
    piddata = serializers.CharField(required=True)
    client_ref_id = serializers.CharField(required=True)
    latlong = serializers.CharField(required=True)
    source_ip = serializers.CharField(required=True)
    pipe = serializers.IntegerField(default=0)
    notify_customer = serializers.IntegerField(default=0)


class GetSettlementAccountsSerializer(serializers.Serializer):
    # user_code = serializers.CharField(required=True)
    service_code = serializers.IntegerField(default=39)