import uuid
from decimal import Decimal, InvalidOperation

from .aeps_service import EkoAEPSService
from aeps.models import AEPSMerchant, AEPSTransaction
from aeps.models import AEPSBank
from aeps_commission.services import process_aeps_commission



class AEPSManager:
    def onboard_merchant(self, data):
        eko = EkoAEPSService()
        api = eko.onboard_merchant(data)

        response_status_id = api.get("response_status_id")
        response_type_id = api.get("response_type_id")

        if response_status_id == 0 or response_type_id in [1290, 1307]:
            user_code = api["data"]["user_code"]

            if response_type_id == 1290:
                AEPSMerchant.objects.create(
                    user_code=user_code,
                    merchant_name=f"{data['first_name']} {data.get('last_name', '')}".strip(),
                    shop_name=data["shop_name"],
                    mobile=data["mobile"],
                    email=data["email"],
                    pan_number=data["pan_number"],
                    address_line=data["address_line"],
                    city=data["city"],
                    state=data["state"],
                    pincode=data["pincode"],
                    district=data.get("district", ""),
                    area=data.get("area", "")
                )

            msg = "Merchant onboarded successfully" if response_type_id == 1290 else "Merchant already exists"

            return {
                "success": True,
                "message": msg,
                "user_code": user_code,
                "response_status_id": response_status_id,
                "response_type_id": response_type_id,
            }

        return {
            "success": False,
            "message": api.get("message", "Onboarding failed"),
            "response_status_id": response_status_id,
            "response_type_id": response_type_id,
            "error": api
        }
    

    def get_available_services(self):
        eko = EkoAEPSService()
        return eko.get_services()
    

    def activate_aeps(self, data):
        eko = EkoAEPSService()
        return eko.activate_aeps_service(data)


    def request_otp(self, mobile):
        eko = EkoAEPSService()
        return eko.request_otp(mobile)
    

    def verify_mobile(self, mobile, otp):
        eko = EkoAEPSService()
        return eko.verify_user_mobile(mobile, otp)
    

    def user_services(self, user_code):
        eko = EkoAEPSService()
        return eko.user_services_enquiry(user_code)
    

    def get_wallet_balance(self, customer_id_type, customer_id, user_code=None):
        eko = EkoAEPSService()
        return eko.get_wallet_balance(customer_id_type, customer_id, user_code)



    def get_mcc_category(self, user_code):
        eko = EkoAEPSService()
        return eko.get_mcc_category(user_code)
    

    def get_states(self, user_code):
        eko = EkoAEPSService()
        return eko.get_states(user_code)

    # -------------------------------------------------------------------------
    # AePS Fingpay Transaction
    # -------------------------------------------------------------------------

    

    def process_transaction(self, data, user=None):
        eko = EkoAEPSService()

        client_ref_id = data.get("client_ref_id") or uuid.uuid4().hex[:20]
        data["client_ref_id"] = client_ref_id

        tx = AEPSTransaction.objects.create(
            user=user,
            user_code=data["user_code"],
            client_ref_id=client_ref_id,
            service_type=int(data["service_type"]),
            customer_id=str(data["customer_id"]),
            bank_code=data["bank_code"],
            amount=Decimal(str(data.get("amount", 0))),
            tx_status=2,
        )

        api_resp = eko.aeps_transaction(data)

        tx_data = api_resp.get("data", {})
        tx_status_raw = tx_data.get("tx_status", "1")

        try:
            tx_status = int(tx_status_raw)
        except (ValueError, TypeError):
            tx_status = 1

        def safe_decimal(val):
            try:
                return Decimal(str(val)) if val not in (None, "", "null") else None
            except InvalidOperation:
                return None

        tx.eko_tid = str(tx_data.get("tid", ""))
        tx.bank_ref_num = str(tx_data.get("bank_ref_num", ""))
        tx.tx_status = tx_status
        tx.aadhaar_masked = str(tx_data.get("aadhaar", ""))
        tx.commission = safe_decimal(tx_data.get("commission"))
        tx.tds = safe_decimal(tx_data.get("tds"))
        tx.customer_balance = str(tx_data.get("customer_balance", ""))
        tx.merchant_name = str(
        tx_data.get("merchantname") or tx_data.get("sender_name") or data.get("customer_name") or ""
    )
        tx.raw_response = api_resp
        tx.message = str(api_resp.get("message", tx_data.get("comment", "")))
        tx.save()

        # ✅ Successful AEPS withdrawal → wallet + commission
        commission_success = False
        commission_message = ""
        commission_payouts = []

        if tx.tx_status == 0:
           commission_success, commission_message, commission_payouts = (
              process_aeps_commission(tx)
            )

        return {
            "success": tx_status == 0,
            "tx_status": tx_status,
            "client_ref_id": client_ref_id,
            "eko_tid": tx.eko_tid,
            "bank_ref_num": tx.bank_ref_num,
            "aadhaar": tx.aadhaar_masked,
            "amount": str(tx.amount),
            "commission": str(tx.commission) if tx.commission is not None else None,
            "tds": str(tx.tds) if tx.tds is not None else None,
            "customer_balance": tx.customer_balance,
            "message": api_resp.get("message", ""),
            "commission_result": {
              "success": commission_success,
              "message": commission_message,
              "payouts": commission_payouts,
             },
            "raw": api_resp,
        }

    # -------------------------------------------------------------------------
    # Transaction Inquiry
    # -------------------------------------------------------------------------

    def transaction_inquiry(self, transaction_ref, user_code):
        eko = EkoAEPSService()
        api_resp = eko.transaction_inquiry(transaction_ref, user_code)

        tx_data = api_resp.get("data", {})
        tx_status_raw = tx_data.get("tx_status")

        try:
            tx_status = int(tx_status_raw)
        except (ValueError, TypeError):
            tx_status = None

        if tx_status is not None:
            AEPSTransaction.objects.filter(
                client_ref_id=transaction_ref
            ).update(
                tx_status=tx_status,
                eko_tid=str(tx_data.get("tid", "")),
                bank_ref_num=str(tx_data.get("bank_ref_num", "")),
                raw_response=api_resp,
            )

        return api_resp

    # -------------------------------------------------------------------------
    # Callback (AePS Gateway)
    # -------------------------------------------------------------------------

    def handle_debit_hook(self, detail):
        eko = EkoAEPSService()

        tx_data = detail.get("data", {})
        client_ref_id = detail.get("client_ref_id", "") or uuid.uuid4().hex[:20]

        service_type_map = {"2": 2, "3": 3, "4": 4, "5": 5}
        service_type = service_type_map.get(str(tx_data.get("type", "3")), 3)

        try:
            amount = Decimal(str(tx_data.get("amount", 0)))
        except InvalidOperation:
            amount = Decimal("0")

        AEPSTransaction.objects.get_or_create(
            client_ref_id=client_ref_id,
            defaults={
                "user_code": str(tx_data.get("user_code", "")),
                "service_type": service_type,
                "customer_id": str(tx_data.get("customer_id", "")),
                "bank_code": str(tx_data.get("bank_code", "")),
                "amount": amount,
                "tx_status": 2,
            },
        )

        return eko.build_callback_allow_response(detail)

    def handle_eko_response(self, detail):
        response = detail.get("response", {})
        tx_data = response.get("data", {})
        client_ref_id = detail.get("client_ref_id", "")

        try:
            tx_status = int(tx_data.get("tx_status", 1))
        except (ValueError, TypeError):
            tx_status = 1

        def safe_decimal(val):
            try:
                return Decimal(str(val)) if val not in (None, "", "null") else None
            except InvalidOperation:
                return None

        AEPSTransaction.objects.filter(client_ref_id=client_ref_id).update(
            tx_status=tx_status,
            eko_tid=str(tx_data.get("tid", "")),
            bank_ref_num=str(tx_data.get("bank_ref_num", "")),
            aadhaar_masked=str(tx_data.get("aadhaar", "")),
            commission=safe_decimal(tx_data.get("commission")),
            tds=safe_decimal(tx_data.get("tds")),
            customer_balance=str(tx_data.get("customer_balance", "")),
            raw_response=detail,
        )

    # -------------------------------------------------------------------------
    # Fund Settlement
    # -------------------------------------------------------------------------

    def initiate_settlement(self, data, user=None):
      """
      Fund settlement: AEPS wallet balance check -> Eko settlement -> wallet debit.
      Saved in AEPSTransaction (service_type 6) so it shows in history.
      The AEPS wallet row stays locked for the whole call so two parallel
      settlements can't spend the same balance.
      """
      if user is None:
          return self._do_settlement(data, user=None)

      from django.db import transaction as db_transaction
      from aeps_commission.models import AEPSWallet
      from aeps_commission.services import money, get_settlement_charge_slab

      amount = money(data.get("amount", 0))
      if amount <= 0:
          return {"status": 1, "success": False, "message": "Settlement amount must be greater than 0"}

      with db_transaction.atomic():
          wallet, _ = AEPSWallet.objects.get_or_create(user=user)
          wallet = AEPSWallet.objects.select_for_update().get(pk=wallet.pk)

          slab = None
          try:
              plan_link = user.commission_plan
              if plan_link.is_active:
                  slab = get_settlement_charge_slab(amount, plan_link.commission_plan)
          except Exception:
              slab = None

          charges = money((slab.total_charge + slab.total_surcharge) if slab else 0)
          required = money(amount + charges)
          if wallet.balance < required:
              return {
                  "status": 1,
                  "success": False,
                  "message": f"Insufficient AEPS wallet balance. Required ₹{required} (amount ₹{amount} + charges ₹{charges}), available ₹{wallet.balance}",
              }

          api_resp, tx = self._do_settlement(data, user=user, return_tx=True)

          tx_status = tx.tx_status
          accepted = str(api_resp.get("status")) == "0" and tx_status != 1
          if accepted:
              api_resp["settlement_deduction"] = self._deduct_settlement(user, amount, slab, tx)
          else:
              api_resp["settlement_deduction"] = None
          return api_resp

    def _deduct_settlement(self, user, amount, slab, tx):
      from aeps_commission.services import process_settlement_deduction, debit_aeps_wallet

      if slab:
          success, message, detail = process_settlement_deduction(user=user, settlement_amount=amount)
          return {"success": success, "message": message, "detail": detail}

      # No charge slab configured for the plan: deduct just the settled amount
      wtx = debit_aeps_wallet(
          user=user,
          amount=amount,
          category="withdrawal_settlement",
          aeps_transaction=tx,
          description=f"AEPS fund settlement of ₹{amount} to bank",
      )
      return {
          "success": True,
          "message": "Settlement amount deducted (no settlement charge slab configured)",
          "detail": {"settlement_amount": str(amount), "charges": "0.00",
                     "closing_balance": str(wtx.closing_balance) if wtx else None},
      }

    def _do_settlement(self, data, user=None, return_tx=False):
      eko = EkoAEPSService()

      # Always generate server-side (like the withdrawal view): a reused
      # client-sent id hit the unique constraint and crashed with a 500.
      client_ref_id = f"SET{uuid.uuid4().hex[:15].upper()}"
      data["client_ref_id"] = client_ref_id

      tx = AEPSTransaction.objects.create(
        user=user,
        user_code=data.get("user_code", ""),
        client_ref_id=client_ref_id,
        service_type=6,  # Fund Settlement
        customer_id=data.get("recipient_id", ""),
        bank_code=data.get("ifsc", ""),
        amount=Decimal(str(data.get("amount", 0))),
        tx_status=2,
      )

      api_resp = eko.initiate_settlement(data)

      tx_data = api_resp.get("data", {})
      tx_status_raw = tx_data.get("tx_status", "1")

      try:
        tx_status = int(tx_status_raw)
      except (ValueError, TypeError):
        tx_status = 1

      def safe_decimal(val):
        try:
            return Decimal(str(val)) if val not in (None, "", "null") else None
        except InvalidOperation:
            return None

      tx.eko_tid = str(tx_data.get("tid", ""))
      tx.bank_ref_num = str(tx_data.get("bank_ref_num", ""))
      tx.tx_status = tx_status
      tx.merchant_name = str(tx_data.get("recipient_name", ""))
      tx.commission = safe_decimal(tx_data.get("fee"))
      tx.tds = safe_decimal(tx_data.get("gst"))
      tx.customer_balance = str(tx_data.get("balance", ""))
      tx.message = str(api_resp.get("message") or tx_data.get("txstatus_desc") or "")
      tx.raw_response = api_resp
      tx.save()

      if return_tx:
          return api_resp, tx
      return api_resp

    def ekyc_otp_request(self, data):
        eko = EkoAEPSService()
        return eko.ekyc_otp_request(data)

    def ekyc_otp_verify(self, data):
        eko = EkoAEPSService()
        return eko.ekyc_otp_verify(data)
    
    def ekyc_biometric(self, data):
       eko = EkoAEPSService()
       return eko.ekyc_biometric(data)

    def daily_authentication(self, data):
       eko = EkoAEPSService()
       return eko.daily_authentication(data)

    def aeps_transaction(self, data):
       eko = EkoAEPSService()
       return eko.aeps_transaction(data)

    def add_settlement_account(self, data):
       eko = EkoAEPSService()
       return eko.add_settlement_account(data)


    def get_bank_list(self):
       return AEPSBank.objects.all()

    # NOTE: a second `initiate_settlement(self, data)` used to be defined here.
    # It silently replaced the one above, so the view's call
    # `initiate_settlement(vd, user=...)` crashed with TypeError on every settlement.

    def balance_inquiry(self, data):
        eko = EkoAEPSService()
        return eko.balance_inquiry(data)

    def mini_statement(self, data):
        eko = EkoAEPSService()
        return eko.mini_statement(data)

    @staticmethod
    def _eko_txn_succeeded(api_resp):
        """
        Eko AePS txn success: tx_status 0. If Eko omits tx_status, fall back to
        the top-level status / response_status_id being 0.
        """
        data = api_resp.get("data") or {}
        if not isinstance(data, dict):
            data = {}
        if data.get("tx_status") not in (None, ""):
            return str(data.get("tx_status")) == "0"
        return str(api_resp.get("status")) == "0" and str(api_resp.get("response_status_id", 0)) == "0"

    def process_mini_statement(self, data, user=None):
        """
        Mini statement: record it in AEPSTransaction (service_type 4, amount 0) so it
        shows in history, and pay the mini-statement commission slab on success.
        Returns Eko's response unchanged (the frontend reads it as-is) plus
        `transaction` and `commission_result` keys.
        """
        eko = EkoAEPSService()

        client_ref_id = f"MS{uuid.uuid4().hex[:16].upper()}"
        data["client_ref_id"] = client_ref_id

        tx = AEPSTransaction.objects.create(
            user=user,
            user_code=data["user_code"],
            client_ref_id=client_ref_id,
            service_type=4,
            customer_id=str(data.get("customer_id", "")),
            bank_code=data["bank_code"],
            amount=Decimal("0"),
            tx_status=2,
        )

        api_resp = eko.mini_statement(data)
        if not isinstance(api_resp, dict):
            api_resp = {"status": 1, "message": "Invalid response from Eko", "raw": str(api_resp)}

        tx_data = api_resp.get("data") if isinstance(api_resp.get("data"), dict) else {}
        success = self._eko_txn_succeeded(api_resp)

        tx.tx_status = 0 if success else 1
        tx.eko_tid = str(tx_data.get("tid", "") or "")
        tx.bank_ref_num = str(tx_data.get("bank_ref_num", "") or "")
        tx.aadhaar_masked = str(tx_data.get("aadhaar", "") or "")
        tx.customer_balance = str(tx_data.get("customer_balance", "") or "")
        tx.merchant_name = str(tx_data.get("merchantname") or tx_data.get("sender_name") or "")
        tx.raw_response = api_resp
        tx.message = str(api_resp.get("message") or tx_data.get("comment") or "")[:255]
        tx.save()

        commission_success, commission_message, commission_payouts = False, "", []
        if success:
            commission_success, commission_message, commission_payouts = process_aeps_commission(tx)

        api_resp["transaction"] = {"client_ref_id": client_ref_id, "tx_status": tx.tx_status}
        api_resp["commission_result"] = {
            "success": commission_success,
            "message": commission_message,
            "payouts": commission_payouts,
        }
        return api_resp

    def get_settlement_accounts(self, data):
        eko = EkoAEPSService()
        return eko.get_settlement_accounts(data)

    