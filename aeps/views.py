from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework import status, viewsets
from rest_framework.permissions import IsAuthenticated, AllowAny
from rest_framework.views import APIView
import uuid

from aeps.serializers import (
    AEPSActivationSerializer, OTPRequestSerializer, OTPVerifySerializer,
    UserServiceEnquirySerializer, WalletBalanceSerializer, MCCCategorySerializer,
    StateRequestSerializer, AEPSTransactionSerializer, AEPSTransactionDetailSerializer,
    TransactionInquirySerializer, AEPSCallbackSerializer, SettlementAccountSerializer,
    InitiateSettlementSerializer, SettlementAccountsQuerySerializer, EKYCOTPRequestSerializer,
    EKYCOTPVerifySerializer, EKYCBiometricSerializer, AEPSDailyAuthenticationSerializer,
    AEPSBankSerializer, SettlementRequestSerializer, BalanceInquirySerializer,
    MiniStatementSerializer, GetSettlementAccountsSerializer
)
from .serializers import OnboardMerchantSerializer
from .services.aeps_manager import AEPSManager
from .utils import inject_eko_identity
from .models import AEPSTransaction
from users.models import Wallet


# testing cashwithdral
import uuid
from decimal import Decimal
from django.conf import settings
from aeps_commission.services import process_aeps_commission


class AEPSMerchantViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    def _update_user_aeps_flag(self, user, flag_name):
        if getattr(user, flag_name, False):
            return
        setattr(user, flag_name, True)
        user.save(update_fields=[flag_name])

    @action(detail=False, methods=["post"])
    def onboard(self, request):
      serializer = OnboardMerchantSerializer(data=request.data)
      serializer.is_valid(raise_exception=True)

      manager = AEPSManager()
      result = manager.onboard_merchant(serializer.validated_data)

    # ✅ user_code mile to save karo, chahe naya onboard ho ya already exist kare
      user_code = result.get("user_code")
      if user_code and request.user.user_code != user_code:
        request.user.user_code = user_code
        request.user.save(update_fields=["user_code"])

      if result.get("response_status_id") == 0:
                self._update_user_aeps_flag(request.user, "aeps_onboard")

      return Response(result, status=200 if result.get("success") else 400)
    @action(detail=False, methods=["get"])
    def services(self, request):
        manager = AEPSManager()
        return Response(manager.get_available_services())

    @action(detail=False, methods=["post"])
    def activate(self, request):
      serializer = AEPSActivationSerializer(data=request.data)
      serializer.is_valid(raise_exception=True)

      vd = inject_eko_identity(
        request.user,
        serializer.validated_data,
        need_customer_id=False
      )

      manager = AEPSManager()
      result = manager.activate_aeps(vd)

      if result.get("response_status_id") == 0:

        # ✅ AEPS activate flag
        self._update_user_aeps_flag(request.user, "aeps_activate")

        # 🔥 AEPS WALLET CREATE (IMPORTANT)
        # Main Wallet has no wallet_type field; AEPS balance lives in AEPSWallet
        from aeps_commission.models import AEPSWallet
        AEPSWallet.objects.get_or_create(user=request.user)

        return Response({
            "success": True,
            "message": "AEPS activated successfully"
        })

      return Response({
        "success": False,
        "message": "AEPS activation failed",
        "data": result
      })

    @action(detail=False, methods=["post"])
    def request_otp(self, request):
        serializer = OTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        manager = AEPSManager()
        return Response(manager.request_otp(serializer.validated_data["mobile"]))

    @action(detail=False, methods=["post"])
    def verify_otp(self, request):
        serializer = OTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        manager = AEPSManager()
        return Response(manager.verify_mobile(
            serializer.validated_data["mobile"],
            serializer.validated_data["otp"],
        ))

    @action(detail=False, methods=["post"])
    def service_status(self, request):
        serializer = UserServiceEnquirySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

        manager = AEPSManager()
        return Response(manager.user_services(vd["user_code"]))

    @action(detail=False, methods=["post"])
    def wallet_balance(self, request):
        serializer = WalletBalanceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data)

        manager = AEPSManager()
        return Response(manager.get_wallet_balance(
            vd["customer_id_type"], vd["customer_id"], vd.get("user_code")
        ))

    @action(detail=False, methods=["post"])
    def mcc_category(self, request):
        serializer = MCCCategorySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

        manager = AEPSManager()
        return Response(manager.get_mcc_category(vd["user_code"]))

    @action(detail=False, methods=["post"])
    def states(self, request):
        serializer = StateRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

        manager = AEPSManager()
        return Response(manager.get_states(vd["user_code"]))

    # -------------------------------------------------------------------------
    # AePS Fingpay Transaction
    # -------------------------------------------------------------------------

    @action(detail=False, methods=["post"])
    def transaction(self, request):
      serializer = AEPSTransactionSerializer(data=request.data)
      serializer.is_valid(raise_exception=True)

      vd = inject_eko_identity(
        request.user,
        serializer.validated_data
      )

      # ✅ Generate unique client reference ID
      vd["client_ref_id"] = f"REF{uuid.uuid4().hex[:12].upper()}"

      manager = AEPSManager()
      result = manager.process_transaction(
        vd,
        user=request.user
      )

      http_status = (
        status.HTTP_200_OK
        if result["success"]
        else status.HTTP_422_UNPROCESSABLE_ENTITY
      )

      return Response(result, status=http_status)


    @action(detail=False, methods=["post"])
    def dummy_withdrawal(self, request):
        """
        TEST ONLY — Eko ko call kiye bina ek successful cash-withdrawal
        transaction simulate karta hai, taaki wallet + commission
        crediting test ho sake.
        """
        if not settings.DEBUG:
            return Response(
                {"success": False, "message": "Not available in production"},
                status=403,





            )

        amount = Decimal(str(request.data.get("amount", 100)))
        client_ref_id = uuid.uuid4().hex[:20]

        tx = AEPSTransaction.objects.create(
            user=request.user,
            user_code=request.user.user_code or "TEST_USER_CODE",
            client_ref_id=client_ref_id,
            service_type=2,  # Cash Withdrawal
            customer_id=request.data.get("customer_id", "9999999999"),
            bank_code=request.data.get("bank_code", "TESTBANK"),
            amount=amount,
            tx_status=0,  # force success — real Eko response yahi bhejta hai success pe
            aadhaar_masked="XXXXXXXX1234",
            customer_balance="0",
            raw_response={"dummy": True},
        )

        from aeps_commission.services import process_aeps_commission
        success, message, payouts = process_aeps_commission(tx)

        return Response({
            "success": True,
            "message": "Dummy withdrawal created",
            "client_ref_id": client_ref_id,
            "amount": str(amount),
            "commission_result": {
                "success": success,
                "message": message,
                "payouts": payouts,
            },
        })

    @action(detail=False, methods=["get"])
    def my_transactions(self, request):
        qs = AEPSTransaction.objects.filter(user=request.user).order_by("-created_at")
        serializer = AEPSTransactionDetailSerializer(qs, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["post"])
    def inquiry(self, request):
        serializer = TransactionInquirySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

        manager = AEPSManager()
        return Response(manager.transaction_inquiry(vd["transaction_ref"], vd["user_code"]))

    # -------------------------------------------------------------------------
    # eKYC
    # -------------------------------------------------------------------------

    @action(detail=False, methods=["post"])
    def ekyc_otp_request(self, request):
        serializer = EKYCOTPRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data)

        manager = AEPSManager()
        return Response(manager.ekyc_otp_request(vd))

    @action(detail=False, methods=["post"])
    def ekyc_otp_verify(self, request):
        serializer = EKYCOTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data)

        manager = AEPSManager()
        return Response(manager.ekyc_otp_verify(vd))

    @action(detail=False, methods=["post"])
    def ekyc_biometric(self, request):
        serializer = EKYCBiometricSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data)

        manager = AEPSManager()
        result = manager.ekyc_biometric(vd)

        if result.get("response_status_id") == 0:
            self._update_user_aeps_flag(request.user, "aeps_ekyc")

        return Response(result)

    @action(detail=False, methods=["post"])
    def daily_authentication(self, request):
        serializer = AEPSDailyAuthenticationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data)

        manager = AEPSManager()
        return Response(manager.daily_authentication(vd))

    # -------------------------------------------------------------------------
    # Balance / Mini Statement
    # -------------------------------------------------------------------------

    @action(detail=False, methods=["post"])
    def balance_inquiry(self, request):
        serializer = BalanceInquirySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data)
        # Frontend sends a hardcoded client_ref_id; Eko needs a unique one per request
        vd["client_ref_id"] = f"BI{uuid.uuid4().hex[:16].upper()}"

        manager = AEPSManager()
        return Response(manager.balance_inquiry(vd))

    @action(detail=False, methods=["post"])
    def mini_statement(self, request):
        serializer = MiniStatementSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        vd = inject_eko_identity(request.user, serializer.validated_data)

        # Records the mini statement + pays mini-statement commission on success
        response = AEPSManager().process_mini_statement(vd, user=request.user)
        return Response(response)

    # -------------------------------------------------------------------------
    # Fund Settlement
    # -------------------------------------------------------------------------

    @action(detail=False, methods=["post"])
    def add_settlement_account(self, request):
        serializer = SettlementAccountSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

        manager = AEPSManager()
        return Response(manager.add_settlement_account(vd))

    @action(detail=False, methods=["get"])
    def settlement_accounts(self, request):
        serializer = SettlementAccountsQuerySerializer(data=request.query_params)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

        manager = AEPSManager()
        return Response(manager.get_settlement_accounts(vd))

    @action(detail=False, methods=["get"])
    def bank_list(self, request):
        manager = AEPSManager()
        banks = manager.get_bank_list()
        serializer = AEPSBankSerializer(banks, many=True)
        return Response(serializer.data)

    @action(detail=False, methods=["post"])
    def initiate_settlement(self, request):
        serializer = SettlementRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

        manager = AEPSManager()
        result = manager.initiate_settlement(vd, user=request.user)  # 🔥 user pass kiya
        return Response(result)

    # @action(detail=False, methods=["post"])
    # def initiate_settlement(self, request):
    #     serializer = SettlementRequestSerializer(data=request.data)
    #     serializer.is_valid(raise_exception=True)

    #     vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

    #     from aeps_commission.services import process_settlement_charge
    #     charge_success, charge_message, charge_detail = process_settlement_charge(
    #         user=request.user, settlement_amount=vd["amount"]
    #     )
    #     if not charge_success:
    #         return Response({"success": False, "message": charge_message}, status=400)

    #     manager = AEPSManager()
    #     result = manager.initiate_settlement(vd)
    #     result["settlement_charge"] = charge_detail
    #     return Response(result)

    # @action(detail=False, methods=["post"])
    # def initiate_settlement(self, request):
    #     serializer = SettlementRequestSerializer(data=request.data)
    #     serializer.is_valid(raise_exception=True)

    #     vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

    #     from aeps_commission.services import process_settlement_deduction

    #     try:
    #         success, message, detail = process_settlement_deduction(
    #             user=request.user, settlement_amount=vd["amount"]
    #         )
    #     except ValueError as e:
    #         return Response({"success": False, "message": str(e)}, status=400)

    #     if not success:
    #         return Response({"success": False, "message": message}, status=400)

    #     manager = AEPSManager()
    #     result = manager.initiate_settlement(vd)
    #     result["settlement_deduction"] = detail
    #     return Response(result)


    

    @action(detail=False, methods=["post"])
    def dummy_settlement(self, request):
        if not settings.DEBUG:
            return Response({"success": False, "message": "Not available in production"}, status=403)

        amount = Decimal(str(request.data.get("amount", 10000)))

        from aeps_commission.services import process_settlement_deduction

        try:
            success, message, detail = process_settlement_deduction(
                user=request.user, settlement_amount=amount
            )
        except ValueError as e:
            return Response({"success": False, "message": str(e)}, status=400)

        return Response({"success": success, "message": message, "detail": detail})

    @action(detail=False, methods=["post"])
    def get_settlement_accounts(self, request):
        serializer = GetSettlementAccountsSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(serializer.errors, status=400)

        vd = inject_eko_identity(request.user, serializer.validated_data, need_customer_id=False)

        response = AEPSManager().get_settlement_accounts(vd)
        return Response(response)
    


    @action(detail=False, methods=["get"])
    def service_types(self, request):
        """
        Returns AePS service_type dropdown options — same name/data as AEPSTransaction model.
        """
        data = [
            {"value": value, "label": f"{value} - {label}"}
            for value, label in AEPSTransaction.SERVICE_TYPE_CHOICES
        ]
        return Response(data)

# ---------------------------------------------------------------------------
# AePS Gateway Callback (no auth required — called by Eko servers)
# ---------------------------------------------------------------------------

class AEPSCallbackView(APIView):
    permission_classes = [AllowAny]

    def options(self, request, *args, **kwargs):
        response = Response(status=status.HTTP_204_NO_CONTENT)
        response["Access-Control-Allow-Methods"] = "POST, OPTIONS"
        response["Access-Control-Allow-Origin"] = "https://stagegateway.eko.in"
        response["Access-Control-Allow-Headers"] = "Content-Type"
        return response

    def post(self, request, *args, **kwargs):
        serializer = AEPSCallbackSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        action_name = serializer.validated_data["action"]
        detail = serializer.validated_data["detail"]

        manager = AEPSManager()

        if action_name == "debit-hook":
            response_data = manager.handle_debit_hook(detail)
        else:
            manager.handle_eko_response(detail)
            response_data = {"status": "received"}

        resp = Response(response_data)
        resp["Access-Control-Allow-Origin"] = "https://stagegateway.eko.in"
        return resp