from django.db import transaction as db_transaction
from decimal import Decimal
import logging
from .eko_service import eko_service
from dmt.models import DMTTransaction, DMTRecipient, DMTChargeScheme, DMTTransactionCharge
from django.contrib.auth import get_user_model
import uuid


User = get_user_model()

logger = logging.getLogger(__name__)

class DMTManager:
    def __init__(self):
        self.eko_service = eko_service
        

    

    
    def get_sender_profile(self, customer_mobile, client_ref_id=None):
        """Sender profile fetch karo, response_type_id se next_step decide karo"""
        response = self.eko_service.get_sender_profile(customer_mobile, client_ref_id)
        response['next_step'] = self._resolve_sender_next_step(response.get('response_type_id'))
        return response

    def onboard_sender(self, customer_mobile, name, dob, residence_address, client_ref_id=None):
        """Naya DMT-Fino sender onboard karo"""
        response = self.eko_service.onboard_sender(
            customer_mobile, name, dob, residence_address, client_ref_id
        )
        response['next_step'] = self._resolve_sender_next_step(response.get('response_type_id'))
        return response

    def sender_biometric_ekyc(self, customer_mobile, aadhar, piddata, client_ref_id=None):
        """Biometric eKYC start karo — OTP trigger hoga"""
        response = self.eko_service.sender_biometric_ekyc(
            customer_mobile, aadhar, piddata, client_ref_id
        )
        response['next_step'] = self._resolve_sender_next_step(response.get('response_type_id'))
        return response

    def validate_sender_ekyc_otp(self, customer_mobile, otp, otp_ref_id, kyc_request_id, client_ref_id=None):
        """Final step — sender KYC complete hota hai yahan"""
        response = self.eko_service.validate_sender_ekyc_otp(
            customer_mobile, otp, otp_ref_id, kyc_request_id, client_ref_id
        )

        if response.get('status') == 0:
            user = User.objects.filter(phone_number=customer_mobile).first()
            if user:
                user.eko_biometric_kyc = True
                user_code = response.get('data', {}).get('user_code')
                if user_code:
                    user.user_code = user_code
                user.save(update_fields=['eko_biometric_kyc', 'user_code'])

        return response

    @staticmethod
    def _resolve_sender_next_step(response_type_id):
        """EKO ke response_type_id ko humare flow ke agle action se map karo"""
        mapping = {
            308: 'onboard_sender',
            300: 'get_sender_profile',
            309: 'get_recipients',
            2134: 'sender_biometric_ekyc',
            2129: 'validate_sender_ekyc_otp',
            2132: 'get_recipients',
        }
        return mapping.get(response_type_id, 'check_response')


    def onboard_user(self, user_data):
        """Onboard user to EKO system"""
        return self.eko_service.onboard_user(user_data)
    

    def verify_customer_identity(self, customer_mobile, otp, otp_ref_id):
        """Verify customer identity with OTP"""
        return self.eko_service.verify_customer_identity(customer_mobile, otp, otp_ref_id)


    def resend_otp(self, customer_mobile):
        """Resend OTP for customer verification"""
        return self.eko_service.resend_otp(customer_mobile)
    

    def create_customer(self, customer_data):
        """Create new customer for DMT"""
        return self.eko_service.create_customer(customer_data)
    

    def get_sender_profile(self, customer_mobile):
        """Get sender profile"""
        return self.eko_service.get_sender_profile(customer_mobile)

    def customer_ekyc_biometric(self, customer_id, aadhar, piddata):
        """Biometric KYC"""
        return self.eko_service.customer_ekyc_biometric(customer_id, aadhar, piddata)

    def verify_ekyc_otp(self, customer_id, otp, otp_ref_id, kyc_request_id):
        """Verify KYC OTP"""
        return self.eko_service.verify_ekyc_otp(customer_id, otp, otp_ref_id, kyc_request_id)

    def add_recipient(self, customer_id, recipient_data, user=None):
      """Add recipient to both EKO aur local database"""
      try:
        eko_response = self.eko_service.add_recipient(
            customer_mobile=customer_id,
            recipient_name=recipient_data['recipient_name'],
            recipient_mobile=recipient_data.get('recipient_mobile', ''),
            account=recipient_data['account'],
            ifsc=recipient_data['ifsc']
        )
        eko_response['next_step'] = 'send_transaction_otp' if eko_response.get('status') == 0 else None

        if eko_response.get('status') == 0:
            try:
                target_user = user or User.objects.filter(username=customer_id).first()

                if target_user:
                    DMTRecipient.objects.create(
                        user=target_user,
                        name=recipient_data['recipient_name'],
                        mobile=recipient_data.get('recipient_mobile', ''),
                        account_number=recipient_data['account'],
                        ifsc_code=recipient_data['ifsc'],
                        eko_recipient_id=eko_response.get('data', {}).get('recipient_id'),
                        is_verified=True,
                        eko_verification_status='verified'
                    )
                    logger.info(f"Recipient saved locally for {target_user.username}")
                else:
                    logger.warning(f"Could not find user for customer_id: {customer_id}")
            except Exception as db_error:
                logger.error(f"Failed to save recipient locally: {str(db_error)}")

        return eko_response

      except Exception as e:
        logger.error(f"Add recipient error: {str(e)}")
        return {"status": 1, "message": f"Failed to add recipient: {str(e)}"}


    def get_recipient_list(self, customer_id):
      """Get recipient list"""
      response = self.eko_service.get_recipient_list(customer_id)

      response_type_id = response.get('response_type_id')
      if response_type_id == 22:
        response['next_step'] = 'add_recipient'
      elif response_type_id == 23:
        response['next_step'] = 'send_transaction_otp'

      return response

    def send_transaction_otp(self, customer_id, recipient_id, amount):
      """Send transaction OTP"""
      response = self.eko_service.send_transaction_otp(customer_id, recipient_id, amount)
      response['next_step'] = 'initiate_transaction' if response.get('response_type_id') == 2133 else None
      return response

    def initiate_transaction(self, customer_id, recipient_id, amount, otp, otp_ref_id):
      """Initiate transaction — har attempt ka apna unique client_ref_id (max 20 chars)"""
      txn_client_ref_id = f"TXN{uuid.uuid4().hex[:12].upper()}"
      return self.eko_service.initiate_transaction(
        customer_id=customer_id,
        recipient_id=recipient_id,
        amount=amount,
        otp=otp,
        otp_ref_id=otp_ref_id,
        client_ref_id=txn_client_ref_id
      )
    
    def transaction_inquiry(self, inquiry_id, is_client_ref_id=False):
        """Check transaction status by TID or client_ref_id"""
        try:
            response = self.eko_service.transaction_inquiry(inquiry_id, is_client_ref_id)
            
            if response.get('status') == 0:
                data = response.get('data', {})
                tx_status = data.get('tx_status')
                
                try:
                    if is_client_ref_id:
                        transaction = DMTTransaction.objects.filter(
                            client_ref_id=inquiry_id
                        ).first()
                    else:
                        transaction = DMTTransaction.objects.filter(
                            eko_tid=inquiry_id
                        ).first()
                    
                    if transaction:
                        transaction.update_from_eko_response(response)
                except Exception as e:
                    logger.error(f"Failed to update transaction record: {str(e)}")
            
            return response
            
        except Exception as e:
            logger.error(f"Transaction inquiry error: {str(e)}")
            return {"status": 1, "message": f"Failed to check transaction status: {str(e)}"}
    

    def refund_transaction(self, tid, otp):
        try:
            transaction = DMTTransaction.objects.filter(eko_tid=tid).first()
            if not transaction:
                return {"status": 1, "message": "Transaction not found"}

            response = self.eko_service.refund_transaction(tid, otp)

            if response.get("status") == 0:
                transaction.status = "cancelled"
                transaction.status_message = "Refund initiated"
                transaction.save()

            return response

        except Exception as e:
            logger.error(f"Refund transaction error: {str(e)}")
            return {"status": 1, "message": str(e)}

    

    def resend_refund_otp(self, tid):
        """Resend OTP for refund"""
        try:
            response = self.eko_service.resend_refund_otp(tid)
            return response
        except Exception as e:
            logger.error(f"Resend refund OTP error: {str(e)}")
            return {"status": 1, "message": f"Failed to resend refund OTP: {str(e)}"}
        

    def initiate_transaction_with_wallet(self, user, transaction_data):
      """
      DMT transaction with charges and distribution
      """
      try:
        with db_transaction.atomic():
            wallet = user.wallet
            
            amount_value = transaction_data['amount']
            if isinstance(amount_value, float):
                transfer_amount = Decimal(str(amount_value))
            elif isinstance(amount_value, str):
                transfer_amount = Decimal(amount_value)
            else:
                transfer_amount = Decimal(str(amount_value))
            
            charge_scheme = self.get_applicable_charge_scheme(user, transfer_amount)
            if not charge_scheme:
                return {
                    "status": 1,
                    "message": "No charge scheme found for this amount"
                }
            
            distribution = charge_scheme.calculate_charges(transfer_amount)
            total_charges = distribution['total_charges']
            
            total_deduction = transfer_amount + total_charges
            
            pin = transaction_data.get('pin')
            if not pin:
                return {
                    "status": 1,
                    "message": "Wallet PIN is required"
                }
            
            if not wallet.verify_pin(pin):
                return {
                    "status": 1,
                    "message": "Invalid wallet PIN"
                }
            
            wallet_balance = Decimal(str(wallet.balance))
            if wallet_balance < total_deduction:
                return {
                    "status": 1,
                    "message": f"Insufficient wallet balance. Required: ₹{total_deduction}, Available: ₹{wallet_balance}"
                }
            
            wallet.balance = wallet_balance - total_deduction
            wallet.save(update_fields=["balance"])
            
            recipient_name = None
            account = None
            ifsc = None

            eko_recipients = self.eko_service.get_recipient_list(
                transaction_data.get("customer_id")
            )

            if eko_recipients.get("status") == 0:
                for r in eko_recipients["data"]["recipient_list"]:
                    if r["recipient_id"] == transaction_data.get("recipient_id"):
                        recipient_name = r.get("recipient_name")
                        account = r.get("account")
                        ifsc = r.get("ifsc")
                        break

            if not recipient_name:
                raise Exception("Recipient details not found")
            
            # FIX: client_ref_id max 20 chars — sirf uuid, customer_id nahi
            txn_client_ref_id = f"TXN{uuid.uuid4().hex[:12].upper()}"
            logger.info(f"===GENERATED client_ref_id ({len(txn_client_ref_id)} chars)===: {txn_client_ref_id}")

            recipient, created = DMTRecipient.objects.get_or_create(
                user=user,
                account_number=account,
                ifsc_code=ifsc,
                defaults={
                    "name": recipient_name,
                    "mobile": transaction_data.get("customer_id"),
                    "eko_recipient_id": transaction_data.get("recipient_id"),
                    "is_active": True,
                }
            )
            
            dmt_transaction = DMTTransaction.objects.create(
                user=user,
                recipient=recipient,
                amount=transfer_amount,
                recipient_name=recipient_name,
                recipient_account=account,
                recipient_ifsc=ifsc,
                sender_mobile=transaction_data.get('customer_id'),
                eko_recipient_id=transaction_data.get('recipient_id'),
                client_ref_id=txn_client_ref_id,
                status='initiated'
            )
            
            charge_record = DMTTransactionCharge.objects.create(
                dmt_transaction=dmt_transaction,
                charge_scheme=charge_scheme,
                transaction_amount=transfer_amount,
                eko_commission=distribution['eko_commission'],
                superadmin_extra_charge=distribution['superadmin_extra'],
                total_charges=total_charges,
                retailer_amount=distribution['retailer_amount'],
                dealer_amount=distribution['dealer_amount'],
                master_amount=distribution['master_amount'],
                admin_amount=distribution['admin_amount'],
                superadmin_amount=distribution['superadmin_amount']
            )
            
            from users.models import Transaction
            Transaction.objects.create(
                wallet=wallet,
                amount=total_deduction,
                transaction_type='debit',
                transaction_category='dmt_transfer',
                description=f"DMT transfer + charges to {transaction_data.get('recipient_name')}",
                created_by=user,
                status='success',
                metadata={
                    'dmt_transaction_id': dmt_transaction.id,
                    'transfer_amount': str(transfer_amount),
                    'total_charges': str(total_charges),
                    'charge_scheme_id': charge_scheme.id
                }
            )
            
            logger.info(f"Wallet deduction: ₹{total_deduction} (₹{transfer_amount} + ₹{total_charges} charges)")
            
            eko_data = {
                'customer_id': transaction_data.get('customer_id'),
                'recipient_id': transaction_data.get('recipient_id'),
                'amount': int(float(transfer_amount)),   # FIX: raw integer, string nahi
                'otp': transaction_data.get('otp'),
                'otp_ref_id': transaction_data.get('otp_ref_id'),
                'client_ref_id': txn_client_ref_id
            }

            # DEBUG: exact payload jo EKO ko jaa raha hai
            logger.info(f"===EKO INITIATE TRANSACTION PAYLOAD===: {eko_data}")
            print(f"===EKO INITIATE TRANSACTION PAYLOAD===: {eko_data}")

            eko_result = self.eko_service.initiate_transaction(**eko_data)

            logger.info(f"===EKO INITIATE TRANSACTION RESULT===: {eko_result}")
            print(f"===EKO INITIATE TRANSACTION RESULT===: {eko_result}")
            
            if eko_result.get('status') == 0:
                dmt_transaction.status = 'success'
                dmt_transaction.eko_tid = eko_result.get('data', {}).get('tid')
                dmt_transaction.client_ref_id = eko_result.get('data', {}).get('client_ref_id')
                dmt_transaction.eko_bank_ref_num = eko_result.get('data', {}).get('bank_ref_num')
                dmt_transaction.save()
                
                charge_record.distribute_to_wallets()
                
                return {
                    "status": 0,
                    "message": "DMT transfer successful",
                    "data": {
                        "transaction_id": dmt_transaction.id,
                        "transfer_amount": str(transfer_amount),
                        "charges": {
                            "eko_commission": str(distribution['eko_commission']),
                            "superadmin_extra": str(distribution['superadmin_extra']),
                            "total_charges": str(total_charges)
                        },
                        "distribution": {
                            "retailer": str(distribution['retailer_amount']),
                            "dealer": str(distribution['dealer_amount']),
                            "master": str(distribution['master_amount']),
                            "admin": str(distribution['admin_amount']),
                            "superadmin": str(distribution['superadmin_amount'])
                        },
                        "wallet_balance": str(wallet.balance)
                    }
                }
            else:
                wallet.balance = Decimal(str(wallet.balance)) + Decimal(str(total_deduction))
                wallet.save(update_fields=["balance"])
                charge_record.delete()
                
                Transaction.objects.create(
                    wallet=wallet,
                    amount=total_deduction,
                    transaction_type='credit',
                    transaction_category='refund',
                    description=f"Refund for failed DMT transfer",
                    created_by=user,
                    status='success'
                )
                
                dmt_transaction.status = 'failed'
                dmt_transaction.status_message = eko_result.get('message')
                dmt_transaction.save()
                
                return {
                    "status": 1,
                    "message": f"DMT transfer failed: {eko_result.get('message')}",
                    "data": {
                        "refund_amount": str(total_deduction),
                        "balance": str(wallet.balance)
                    }
                }
                
      except Exception as e:
        logger.error(f"DMT payment error: {str(e)}")
        return {
            "status": 1,
            "message": f"Payment processing failed: {str(e)}"
        }
    
    def get_applicable_charge_scheme(self, user, amount):
        try:

            user_plan_obj = user.commission_plan
            if not user_plan_obj:
                logger.error(f"No commission plan assigned to user {user.id}")
                return None

            plan = user_plan_obj.commission_plan

            scheme = DMTChargeScheme.objects.filter(
                plan=plan,
                amount_from__lte=amount,
                amount_to__gte=amount,
                is_active=True
            ).order_by("amount_from").first()

            if not scheme:
                logger.error(
                    f"No charge scheme found for plan {plan.name} and amount {amount}"
                )
                return None

            return scheme

        except Exception as e:
            logger.error(f"Error getting charge scheme: {str(e)}")
            return None

dmt_manager = DMTManager()