import os
import requests
import json
import time
import base64
import hmac
import hashlib
from django.conf import settings
import logging
from django.contrib.auth import get_user_model

User = get_user_model()

logger = logging.getLogger(__name__)

class EkoAPIService:
    def __init__(self):
        self.base_url = "https://api.eko.in:25002/ekoicici/v3"
        
        # Credentials come from .env (same keys bbps/aeps use)
        self.developer_key = os.getenv("EKO_DEVELOPER_KEY")
        self.access_key = os.getenv("EKO_SECRET_KEY")
        self.initiator_id = os.getenv("EKO_INITIATOR_ID")
        self.EKO_USER_CODE = os.getenv("EKO_USER_CODE")
        self.timeout = 30

    def generate_signature(self, concat_string=None):
        timestamp = str(int(time.time() * 1000))
        encoded_key = base64.b64encode(self.access_key.encode()).decode()

        hashed = hmac.new(encoded_key.encode(), timestamp.encode(), hashlib.sha256).digest()
        secret_key = base64.b64encode(hashed).decode()

        request_hash = None
        if concat_string:
            rh = hmac.new(encoded_key.encode(), concat_string.encode(), hashlib.sha256).digest()
            request_hash = base64.b64encode(rh).decode()

        return secret_key, timestamp, request_hash

    def get_headers(self, concat_string=None):
        secret_key, ts, request_hash = self.generate_signature(concat_string)

        headers = {
            "accept": "application/json",
            "developer_key": self.developer_key,
            "secret-key": secret_key,
            "secret-key-timestamp": ts,
            "content-type": "application/x-www-form-urlencoded"
        }

        if request_hash:
            headers["request_hash"] = request_hash

        return headers

    def make_request(self, method, endpoint, data=None, concat_string=None, force_json=False):
        url = f"{self.base_url}{endpoint}"

        # Default headers (form)
        headers = self.get_headers(concat_string)

        # If JSON forced (biometric case)
        if force_json:
            headers["content-type"] = "application/json"

        logger.info(f"EKO API Request: {method} {url}")
        logger.info(f"Payload: {data}")

        try:
            if method.upper() == "PUT":
                if force_json:
                    response = requests.put(url, json=data, headers=headers, timeout=self.timeout)
                else:
                    response = requests.put(url, data=data, headers=headers, timeout=self.timeout)

            elif method.upper() == "POST":
                if force_json:
                    response = requests.post(url, json=data, headers=headers, timeout=self.timeout)
                else:
                    response = requests.post(url, data=data, headers=headers, timeout=self.timeout)

            elif method.upper() == "GET":
                response = requests.get(url, params=data, headers=headers, timeout=self.timeout)

            else:
                return {"status": 1, "message": "Invalid method"}

            logger.info(f"EKO API Response Status: {response.status_code}")
            logger.info(f"Response: {response.text}")

            try:
                return response.json()
            except json.JSONDecodeError:
                return {
                    "status": 1,
                    "message": "Invalid JSON response",
                    "raw_response": response.text
                }

        except Exception as e:
            logger.error(str(e))
            return {"status": 1, "message": str(e)}

    
    def get_sender_profile(self, customer_mobile, client_ref_id=None):
        """
        Get Sender Profile
        GET /customer/payment/dmt-fino/sender/{customer_id}
        response_type_id: 308=not found | 309=found,KYC done |
                           2134=found,biometric eKYC pending | 2129=validate OTP pending
        """
        endpoint = f"/customer/payment/dmt-fino/sender/{customer_mobile}"

        params = {
            "initiator_id": self.initiator_id,
            "user_code": self.EKO_USER_CODE,
        }
        if client_ref_id:
            params["client_ref_id"] = client_ref_id

        return self.make_request("GET", endpoint, data=params)

    def onboard_sender(self, customer_mobile, name, dob, residence_address, client_ref_id=None):
        """
        Onboard Sender
        POST /customer/payment/dmt-fino/sender/{customer_id}
        response_type_id: 2134=onboarded,KYC pending -> eKYC
                           300=already onboarded,KYC pending -> get_sender_profile se recheck karo
                           309=already onboarded,KYC complete -> recipients
        """
        endpoint = f"/customer/payment/dmt-fino/sender/{customer_mobile}"

        payload = {
            "initiator_id": self.initiator_id,
            "name": name,
            "dob": dob,
            "residence_address": json.dumps(residence_address),
        }
        if client_ref_id:
            payload["client_ref_id"] = client_ref_id

        return self.make_request("POST", endpoint, payload, force_json=True)

    def sender_biometric_ekyc(self, customer_mobile, aadhar, piddata, client_ref_id=None):
        """
        Sender eKYC (Biometric)
        PUT /customer/payment/dmt-fino/sender/{customer_id}/otp
        Success par kyc_request_id + otp_ref_id milte hain — agle step ke liye chahiye.
        """
        endpoint = f"/customer/payment/dmt-fino/sender/{customer_mobile}/otp"

        payload = {
            "initiator_id": self.initiator_id,
            "aadhar": aadhar,
            "piddata": piddata,
        }
        if client_ref_id:
            payload["client_ref_id"] = client_ref_id

        return self.make_request("PUT", endpoint, payload, force_json=True)

    def validate_sender_ekyc_otp(self, customer_mobile, otp, otp_ref_id, kyc_request_id, client_ref_id=None):
        """
        Validate eKYC OTP
        PUT /customer/payment/dmt-fino/sender/{customer_id}/otp/verify
        Success par sender fully KYC-verified (monthly limit -> ₹25,000).
        """
        endpoint = f"/customer/payment/dmt-fino/sender/{customer_mobile}/otp/verify"

        payload = {
            "initiator_id": self.initiator_id,
            "otp": otp,
            "otp_ref_id": otp_ref_id,
            "kyc_request_id": kyc_request_id,
        }
        if client_ref_id:
            payload["client_ref_id"] = client_ref_id

        return self.make_request("PUT", endpoint, payload, force_json=True)


    def onboard_user(self, user_data):
        """User Onboarding - PUT /v1/user/onboard"""
        endpoint = "/v1/user/onboard"

        residence_address_json = json.dumps(user_data["residence_address"])

        payload = {
            "initiator_id": self.initiator_id,
            "user_code": self.EKO_USER_CODE,
            "pan_number": user_data["pan_number"],
            "mobile": user_data["mobile"],
            "first_name": user_data["first_name"],
            "last_name": user_data["last_name"],
            "email": user_data["email"],
            "residence_address": residence_address_json,
            "dob": user_data["dob"],
            "shop_name": user_data["shop_name"]
        }

        return self.make_request("PUT", endpoint, payload)
    


    # def get_sender_profile(self, customer_mobile):
    #     """GET SENDER PROFILE - GET /v3/customer/profile/{customer_mobile}/dmt-fino"""
    #     endpoint = f"/v3/customer/profile/{customer_mobile}"
        
    #     params = {
    #         "initiator_id": self.initiator_id,
    #         "user_code": self.EKO_USER_CODE
    #     }

    #     return self.make_request("GET", endpoint, data=params)
    


    def create_customer(self, customer_data):
      """
      Create Customer for DMT
      POST /v3/customer/account/{customer_id}/dmt-fino
      """
      customer_id = customer_data.get("mobile")

      if not customer_id:
        return {"status": 1, "message": "Customer mobile number is required"}

      endpoint = f"/v3/customer/account/{customer_id}/dmt-fino"

      residence_address = {
        "line": customer_data.get("address_line", "India"),
        "city": customer_data.get("city", ""),
        "state": customer_data.get("state", ""),
        "pincode": customer_data.get("pincode", ""),
        "district": customer_data.get("district", ""),
        "area": customer_data.get("area", "")
      }
      print("Customer:", customer_id)  # Debugging line

      # Phone number se user nikalo
      user = User.objects.filter(phone_number=customer_id).first()
      print("User found:", user)  # Debugging line

      if not user or not user.user_code:
        return {
            "status": 1,
            "message": "User not found or user_code not available"
        }

      residence_address_json = json.dumps(residence_address)

      payload = {
        "initiator_id": self.initiator_id,
        "name": customer_data.get("name", ""),
        "user_code": user.user_code,   # <-- DB wala user_code
        "dob": customer_data.get("dob", ""),
        "residence_address": residence_address_json
      }

      if customer_data.get("skip_verification"):
        payload["skip_verification"] = "true"

      return self.make_request("POST", endpoint, payload)
    def verify_customer_identity(self, customer_mobile, otp, otp_ref_id):
        """Verify Customer OTP - CORRECT PAYLOAD FORMAT"""
        endpoint = "/v3/customer/account/otp/verify"
        user = User.objects.filter(phone_number=customer_id).first()
        print("User found:", user)  # Debugging line
        
        payload = {
            "initiator_id": self.initiator_id,
            "user_code": user.user_code,  # <-- DB wala user_code
            "customer_id": customer_mobile,
            "otp": str(otp),
            "otp_ref_id": otp_ref_id,
            "service_code": "80"
        }
        
        return self.make_request("POST", endpoint, payload)

    def resend_otp(self, customer_mobile):
        """Resend OTP - CORRECT ENDPOINT"""
        endpoint = f"/v2/customers/mobile_number:{customer_mobile}/otp"

        user = User.objects.filter(phone_number=customer_id).first()
        print("User found:", user)  # Debugging line
        
        payload = {
            "initiator_id": self.initiator_id,
            "user_code": user.user_code,  # <-- DB wala user_code
        }
        
        return self.make_request("POST", endpoint, payload)



    def customer_ekyc_biometric(self, customer_id, aadhar, piddata):
        endpoint = f"/v3/customer/account/{customer_id}/dmt-fino/ekyc"

        user = User.objects.filter(phone_number=customer_id).first()
        print("User found:", user)  # Debugging line

        payload = {
            "initiator_id": self.initiator_id,
            "user_code": user.user_code,
            "aadhar": aadhar,
            "piddata": piddata
        }

        return self.make_request("POST", endpoint, data=payload, force_json=True)




    def verify_ekyc_otp(self, customer_id, otp, otp_ref_id, kyc_request_id):
      endpoint = f"/v3/customer/account/{customer_id}/dmt-fino/otp/verify"

      user = User.objects.filter(phone_number=customer_id).first()
      print("User found:", user)

      payload = {
        "otp": otp,
        "otp_ref_id": otp_ref_id,
        "kyc_request_id": kyc_request_id,
        "user_code": user.user_code,
        "initiator_id": self.initiator_id
      }

      response = self.make_request("POST", endpoint, data=payload)

      print("EKO Response:", response)

    # KYC successful
      if (
        user
        and isinstance(response, dict)
        and response.get("response_status_id") == 0
      ):
        user.eko_biometric_kyc = True
        user.save(update_fields=["eko_biometric_kyc"])

      return response

    def add_recipient(self, customer_mobile, recipient_name, recipient_mobile, account, ifsc, client_ref_id=None):
      """
      Add Recipient
      POST /customer/payment/dmt-fino/sender/{customer_id}/recipient
      response_type_id: 43 = added -> send_transaction_otp
      """
      endpoint = f"/customer/payment/dmt-fino/sender/{customer_mobile}/recipient"

      payload = {
        "initiator_id": self.initiator_id,
        "recipient_mobile": recipient_mobile,
        "recipient_name": recipient_name,
        "ifsc": ifsc,
        "account": account,
      }
      if client_ref_id:
        payload["client_ref_id"] = client_ref_id

      return self.make_request("POST", endpoint, payload, force_json=True)


    def get_recipient_list(self, customer_mobile, client_ref_id=None):
      """
      Get Recipients
      GET /customer/payment/dmt-fino/sender/{customer_id}/recipients
      response_type_id: 22 = koi recipient nahi -> add_recipient
                       23 = recipients mile -> send_transaction_otp
      """
      endpoint = f"/customer/payment/dmt-fino/sender/{customer_mobile}/recipients"

      params = {
        "initiator_id": self.initiator_id,
      }
      if client_ref_id:
        params["client_ref_id"] = client_ref_id

      return self.make_request("GET", endpoint, data=params)

    def send_transaction_otp(self, customer_id, recipient_id, amount, client_ref_id=None):
      """
      Send Transaction OTP
      POST /customer/payment/dmt-fino/otp
      response_type_id: 2133 = OTP sent -> initiate_transaction
      """
      endpoint = "/customer/payment/dmt-fino/otp"

      payload = {
        "initiator_id": self.initiator_id,
        "customer_id": customer_id,
        "recipient_id": recipient_id,
        "amount": int(float(amount)),
      }
      if client_ref_id:
        payload["client_ref_id"] = client_ref_id

      return self.make_request("POST", endpoint, payload, force_json=True)

    def initiate_transaction(self, customer_id, recipient_id, amount, otp, otp_ref_id, client_ref_id):
      """
      Initiate Transfer
      POST /customer/payment/dmt-fino
      """
      endpoint = "/customer/payment/dmt-fino"

      payload = {
        "initiator_id": self.initiator_id,
        "customer_id": customer_id,
        "recipient_id": recipient_id,
        "amount": amount,
        "otp": otp,
        "otp_ref_id": otp_ref_id,
        "client_ref_id": client_ref_id,
        "channel": 2,
        "state": "1",
      }

      return self.make_request("POST", endpoint, payload, force_json=True)

    def transaction_inquiry(self, inquiry_id, is_client_ref_id=False):
        """
        Transaction Inquiry
        GET /v1/transactions/{tid} OR /v1/transactions/client_ref_id:{client_ref_id}
        """
        if is_client_ref_id:
            endpoint = f"/v1/transactions/client_ref_id:{inquiry_id}"
        else:
            endpoint = f"/v1/transactions/{inquiry_id}"

        user = User.objects.filter(phone_number=customer_id).first()
        print("User found:", user)  # Debugging line
        
        params = {
            "initiator_id": self.initiator_id,
            "user_code": user.user_code,  # <-- DB wala user_code
        }
        
        return self.make_request("GET", endpoint, data=params)
    


    def refund_transaction(self, tid, otp):
        """
        Refund Transaction
        POST /v2/transactions/{tid}/refund
        """
        endpoint = f"/v2/transactions/{tid}/refund"
        user = User.objects.filter(phone_number=customer_id).first()
        print("User found:", user)  # Debugging line
        
        payload = {
            "initiator_id": self.initiator_id,
            "user_code": user.user_code,
            "otp": otp,
            "state": 1
        }
        
        return self.make_request("POST", endpoint, payload)
    

    def resend_refund_otp(self, tid):
        """
        Resend Refund OTP
        POST /v1/transactions/{tid}/refund/otp
        """
        endpoint = f"/v1/transactions/{tid}/refund/otp"
        
        
        payload = {
            "initiator_id": self.initiator_id
        }
        
        return self.make_request("POST", endpoint, payload)



eko_service = EkoAPIService()