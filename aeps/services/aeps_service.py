import time
import base64
import hmac
import hashlib
import json
import requests
import os
import base64
import xml.etree.ElementTree as ET
from Crypto.PublicKey import RSA
from Crypto.Cipher import PKCS1_v1_5



class EkoAEPSService:

    RAW_PUBLIC_KEY = (
      "MIGfMA0GCSqGSIb3DQEBAQUAA4GNADCBiQKBgQCaFyrzeDhMaFLx+LZUNOOO14Pj9aPfr+1WOanDgDHxo9NekENYcWUftM9Y17ul2pXr3bqw0GCh4uxNoTQ5cTH4buI42LI8ibMaf7Kppq9MzdzI9/7pOffgdSn+P8J64CJAk3VrVswVgfy8lABt7fL8R6XReI9x8ewwKHhCRTwBgQIDAQAB"
      )

    # Eko ne diya hua fixed wadh value — daily authentication piddata mein zaroori hai
    WADH_VALUE = "E0jzJ/P8UopUHAieZn8CKqS4WPMi5ZSYXgfnlfkWjrc="

    def encrypt_aadhaar(self, aadhaar):
      key_bytes = base64.b64decode(self.RAW_PUBLIC_KEY)
      key = RSA.import_key(key_bytes)
      cipher = PKCS1_v1_5.new(key)
      encrypted = cipher.encrypt(aadhaar.encode("utf-8"))
      return base64.b64encode(encrypted).decode()

    def inject_wadh(self, piddata_xml):
        """
        Eko ko <PidData> ke andar ek sibling <wadh> element chahiye
        (DeviceInfo ka attribute nahi) — jaisa unke sample mein dikhaya gaya:

            <PidData>
              <Data ...>...</Data>
              <DeviceInfo ... />
              <Skey>...</Skey>
              <Hmac>...</Hmac>
              <wadh>UniqueHashValue</wadh>
            </PidData>

        RD Service (Mantra/Morpho/etc.) apne response mein ye tag kabhi nahi
        deta, isliye submit karne se pehle yahan inject karna zaroori hai.
        """
        if not piddata_xml:
            return piddata_xml

        try:
            root = ET.fromstring(piddata_xml)
        except ET.ParseError:
            # agar parse hi nahi ho paya to jaisa hai waisa hi wapas bhej do
            return piddata_xml

        # agar already <wadh> element maujood hai to dobara add mat karo
        existing = root.find("wadh")
        if existing is None:
            wadh_el = ET.SubElement(root, "wadh")
            wadh_el.text = self.WADH_VALUE
        elif not (existing.text or "").strip():
            existing.text = self.WADH_VALUE

        xml_body = ET.tostring(root, encoding="unicode")

        # original XML declaration preserve karo agar thi
        if piddata_xml.lstrip().startswith("<?xml"):
            declaration = piddata_xml.split("?>", 1)[0] + "?>"
            return declaration + xml_body

        return xml_body

    def __init__(self):
        self.base_url = "https://api.eko.in:25002/ekoicici"
        self.v3_base_url = "https://api.eko.in:25002/ekoapi"
        self.developer_key = os.getenv("EKO_DEVELOPER_KEY")
        self.access_key = os.getenv("EKO_SECRET_KEY")
        self.initiator_id = os.getenv("EKO_INITIATOR_ID")

    def generate_secret(self):
        ts = str(int(time.time() * 1000))
        encoded_key = base64.b64encode(self.access_key.encode()).decode()
        hashed = hmac.new(encoded_key.encode(), ts.encode(), hashlib.sha256).digest()
        secret = base64.b64encode(hashed).decode()
        return secret, ts

    def generate_request_hash(self, ts, concat_string):
        encoded_key = base64.b64encode(self.access_key.encode()).decode()
        hashed = hmac.new(encoded_key.encode(), concat_string.encode(), hashlib.sha256).digest()
        return base64.b64encode(hashed).decode()

    def onboard_merchant(self, merchant_data):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "content-type": "application/x-www-form-urlencoded",
            "accept": "application/json"
        }

        data = {
            "initiator_id": self.initiator_id,
            "pan_number": merchant_data["pan_number"],
            "mobile": merchant_data["mobile"],
            "first_name": merchant_data["first_name"],
            "middle_name": merchant_data.get("middle_name", ""),
            "last_name": merchant_data.get("last_name", ""),
            "email": merchant_data["email"],
            "dob": merchant_data["dob"],
            "shop_name": merchant_data["shop_name"],
            "residence_address": json.dumps({
                "line": merchant_data["address_line"],
                "city": merchant_data["city"],
                "state": merchant_data["state"],
                "pincode": merchant_data["pincode"],
            })
        }

        encoded = "&".join([f"{k}={v}" for k, v in data.items()])

        url = self.base_url + "/v1/user/onboard"
        resp = requests.put(url, headers=headers, data=encoded)
        return resp.json()

    def get_services(self):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "accept": "application/json"
        }

        url = f"{self.base_url}/v1/user/services?initiator_id={self.initiator_id}"

        resp = requests.get(url, headers=headers)
        return resp.json()

    def ekyc_otp_request(self, data):
      secret, ts = self.generate_secret()

      headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "accept": "application/json",
        "content-type": "application/x-www-form-urlencoded",
     }

      encrypted_aadhaar = self.encrypt_aadhaar(data["aadhar"])

      print("Original Aadhaar:", data["aadhar"])
      print("Encrypted Aadhaar:", encrypted_aadhaar)

      form_data = {
        "initiator_id": self.initiator_id,
        "user_code": data["user_code"],
        "customer_id": data["customer_id"],
        "aadhar": self.encrypt_aadhaar(data["aadhar"]),
        "latlong": data["latlong"],
     }

      url = f"{self.base_url}/v3/user/collection/aeps-fingpay/kyc/otp"

      resp = requests.post(
        url,
        headers=headers,
        data=form_data,
     )

      print(resp.status_code)
      print(resp.text)

      try:
        return resp.json()
      except ValueError:
        return {
            "status": resp.status_code,
            "response": resp.text,
        }

    def ekyc_otp_verify(self, data):
      secret, ts = self.generate_secret()

      headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "accept": "application/json",
        "content-type": "application/x-www-form-urlencoded",
      }

      form_data = {
        "initiator_id": self.initiator_id,
        "user_code": data["user_code"],
        "customer_id": data["customer_id"],
        "aadhar": data["aadhar"],
        "otp": data["otp"],
        "otp_ref_id": data["otp_ref_id"],
        "reference_tid": data["reference_tid"],
        "latlong": data["latlong"],
      }

      url = f"{self.base_url}/v3/user/collection/aeps-fingpay/kyc/otp/verify"

      resp = requests.put(
        url,
        headers=headers,
        data=form_data,
     )

      print(resp.status_code)
      print(resp.text)

      try:
        return resp.json()
      except ValueError:
        return {
            "status": resp.status_code,
            "response": resp.text,
        }

    def ekyc_biometric(self, data):
       secret, ts = self.generate_secret()

       headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "content-type": "application/json",
        "accept": "application/json",
      }

       payload = {
        "initiator_id": self.initiator_id,
        "user_code": data["user_code"],
        "customer_id": data["customer_id"],
        "client_ref_id": data["client_ref_id"],
        "latlong": data["latlong"],
        "reference_tid": data["reference_tid"],
        "otp_ref_id": data["otp_ref_id"],
        "bank_code": data["bank_code"],
        "ekyc_flag": data.get("ekyc_flag", "1"),
        "aadhar": self.encrypt_aadhaar(data["aadhar"]),
        # yahan bhi wadh inject karna zaroori hai — same requirement
        "piddata": self.inject_wadh(data["piddata"]),
      }

       url = f"{self.base_url}/v3/user/collection/aeps-fingpay/kyc/biometric"

       resp = requests.put(
        url,
        headers=headers,
        json=payload
      )

       print(resp.status_code)
       print(resp.text)

       try:
        return resp.json()
       except ValueError:
        return {
            "status": resp.status_code,
            "response": resp.text,
        }

    def daily_authentication(self, data):
       secret, ts = self.generate_secret()

       headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "content-type": "application/json",
        "accept": "application/json",
       }

       # ── FIX: <wadh> ko PidData ke sibling element ke roop me inject karo ──
       fixed_piddata = self.inject_wadh(data["piddata"])

       payload = {
        "initiator_id": self.initiator_id,
        "service_code": "43",
        "user_code": data["user_code"],
        "customer_id": data["customer_id"],
        "client_ref_id": data["client_ref_id"],
        "latlong": data["latlong"],
        "bank_code": data["bank_code"],
        "aadhar": self.encrypt_aadhaar(data["aadhar"]),
        "piddata": fixed_piddata,
      }

       url = f"{self.base_url}/v3/user/collection/aeps-fingpay/kyc/biometric/daily"

       print("URL:", url)
       print("Headers:", headers)
       print("Payload:", json.dumps(payload, indent=4))

       resp = requests.put(
        url,
        headers=headers,
        json=payload
      )

       print("Status Code:", resp.status_code)
       print("Response:", resp.text)

       try:
        return resp.json()
       except ValueError:
        return {
            "status_code": resp.status_code,
            "response": resp.text,
        }

    def aeps_transaction(self, data):
      secret, ts = self.generate_secret()

      # PidData ke andar wadh inject karo (Eko ka NPCI-compliant requirement)
      fixed_piddata = self.inject_wadh(data["piddata"])

    # Docs ke hisab se sirf yehi body params chahiye:
    # initiator_id, client_ref_id, user_code, bank_code, aadhar,
    # latlong, piddata, amount
      payload = {
        "initiator_id": self.initiator_id,
        "client_ref_id": data["client_ref_id"],
        "user_code": data["user_code"],
        "bank_code": data["bank_code"],
        "aadhar": self.encrypt_aadhaar(data["aadhar"]),
        "latlong": data["latlong"],
        "piddata": fixed_piddata,
        "amount": int(data["amount"]),
      }

      headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "content-type": "application/json",
        "accept": "application/json",
      }

    # customer_id sirf path param hai (docs ke hisab se) — body mein nahi jaata
      url = f"{self.base_url}/v3/customer/collection/aeps-fingpay/cash-withdrawl/{data['customer_id']}"

      print("URL:", url)
      print("Headers:", headers)
      print("Payload:", json.dumps(payload, indent=4))

      resp = requests.post(
        url,
        headers=headers,
        json=payload
      )

      print("Status Code:", resp.status_code)
      print("Response:", resp.text)

      try:
        return resp.json()
      except ValueError:
        return {
            "status_code": resp.status_code,
            "response": resp.text,
        }


    def balance_inquiry(self, data):
      secret, ts = self.generate_secret()

      fixed_piddata = self.inject_wadh(data["piddata"])

    # ✅ FIX: docs ke hisab se sirf ye fields chahiye —
    # 'amount' field bilkul nahi bhejni, "Invaid amount value" isi wajah se aa raha tha
      payload = {
        "initiator_id": self.initiator_id,
        "client_ref_id": data["client_ref_id"],
        "user_code": data["user_code"],
        "bank_code": data["bank_code"],
        "aadhar": self.encrypt_aadhaar(data["aadhar"]),
        "latlong": data["latlong"],
        "piddata": fixed_piddata,
      }

    # concat_string mein bhi amount ki jagah likely "0" nahi jaana chahiye —
    # docs balance-enquiry ke liye request_hash ka mention hi nahi karte,
    # cash-withdrawal ki tarah is endpoint ko shayad request_hash chahiye hi na ho.
    # Pehle bina request_hash ke try karo:

      headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "content-type": "application/json",
        "accept": "application/json",
      }

      url = f"{self.base_url}/v3/customer/collection/aeps-fingpay/balance-enquiry/{data['customer_id']}"

      print("URL:", url)
      print("Payload:", json.dumps(payload, indent=4))

      resp = requests.post(
        url,
        headers=headers,
        json=payload
      )

      print(resp.status_code)
      print(resp.text)

      try:
        return resp.json()
      except ValueError:
        return {
            "status_code": resp.status_code,
            "response": resp.text,
        }

    def mini_statement(self, data):
     secret, ts = self.generate_secret()

     encrypted_aadhar = self.encrypt_aadhaar(data["aadhar"])
     fixed_piddata = self.inject_wadh(data["piddata"])

     payload = {
        "initiator_id": self.initiator_id,
        "client_ref_id": data["client_ref_id"],
        "user_code": data["user_code"],
        "bank_code": data["bank_code"],
        "aadhar": encrypted_aadhar,
        "latlong": data["latlong"],
        "piddata": fixed_piddata,
     }

     concat_string = (
        f"{ts}"
        f"{data['aadhar']}"
        f"0"
        f"{data['user_code']}"
     )

     request_hash = self.generate_request_hash(ts, concat_string)

     headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "request_hash": request_hash,
        "Content-Type": "application/json",
        "Accept": "application/json",
     }

     url = f"{self.base_url}/v3/customer/collection/aeps-fingpay/mini-statement/{data['customer_id']}"

     print("=" * 80)
     print("URL:")
     print(url)

     print("\nHEADERS:")
     for k, v in headers.items():
        print(f"{k}: {v}")

     print("\nPAYLOAD:")
     print(json.dumps(payload, indent=4))

     print("\nREQUEST HASH:")
     print(request_hash)

     response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=60
     )

     print("\nSTATUS CODE:")
     print(response.status_code)

     print("\nRESPONSE:")
     print(response.text)
     print("=" * 80)

     try:
        return response.json()
     except ValueError:
        return {
            "status_code": response.status_code,
            "response": response.text,
        }

    def add_settlement_account(self, data):
      secret, ts = self.generate_secret()

      headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "content-type": "application/json",
        "accept": "application/json",
      }

      payload = {
        "initiator_id": self.initiator_id,
        "user_code": data["user_code"],
        "bank_id": int(data["bank_id"]),
        "ifsc": data["ifsc"].strip().upper(),
        "service_code": int(data.get("service_code", 39)),
        "account": str(data["account"]).strip(),
      }

      url = f"{self.base_url}/v3/user/payment/aeps/settlement/account"

      print("URL:", url)
      print("Headers:", headers)
      print("Payload:", json.dumps(payload, indent=4))

      resp = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=60
      )

      print("Status:", resp.status_code)
      print("Response:", resp.text)

      try:
        return resp.json()
      except ValueError:
        return {
            "status_code": resp.status_code,
            "response": resp.text,
        }


    def get_settlement_accounts(self, data):
      secret, ts = self.generate_secret()

      headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "accept": "application/json",
      }

      params = {
        "initiator_id": self.initiator_id,
        "user_code": data["user_code"],
      }

      url = f"{self.base_url}/v3/user/payment/aeps/settlement/accounts"

      print("=" * 80)
      print("URL:", url)
      print("Headers:", headers)
      print("Query Params:", params)

      response = requests.get(
      url,
      headers=headers,
      params=params,
      timeout=60,
      )

      print("=" * 80)
      print("URL:", url)
      print("Status Code:", response.status_code)
      print("Content-Type:", response.headers.get("Content-Type"))
      print("Response:")
      print(response.text)
      print("=" * 80)

      try:
       return response.json()
      except ValueError:
        return {
          "status_code": response.status_code,
          "content_type": response.headers.get("Content-Type"),
          "response": response.text,
       }

    def initiate_settlement(self, data):
       secret, ts = self.generate_secret()

       headers = {
        "developer_key": self.developer_key,
        "secret-key": secret,
        "secret-key-timestamp": ts,
        "content-type": "application/x-www-form-urlencoded",
        "accept": "application/json",
       }

       form_data = {
        "initiator_id": self.initiator_id,
        "service_code": data.get("service_code", "39"),
        "amount": str(data["amount"]),
        "recipient_id": data["recipient_id"],
        "payment_mode": data.get("payment_mode", 5),
        "client_ref_id": data["client_ref_id"],
        "user_code": data["user_code"],
       }

       url = (
        f"{self.base_url}/v3/user/payment/aeps/settlement"
        
       )

       print("=" * 80)
       print("URL:", url)
       print("Headers:", headers)
       print("Form Data:", form_data)

       resp = requests.post(
        url,
        headers=headers,
        data=form_data,
       )

       print("Status Code:", resp.status_code)
       print("Response:", resp.text)

       try:
        return resp.json()
       except ValueError:
        return {
            "status_code": resp.status_code,
            "response": resp.text,
        }

    def request_otp(self, mobile):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "content-type": "application/x-www-form-urlencoded",
            "accept": "application/json"
        }

        data = f"initiator_id={self.initiator_id}&mobile={mobile}"

        url = f"{self.base_url}/v1/user/request/otp"

        resp = requests.put(url, headers=headers, data=data)
        return resp.json()

    def verify_user_mobile(self, mobile, otp):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "content-type": "application/x-www-form-urlencoded",
            "accept": "application/json"
        }

        data = f"initiator_id={self.initiator_id}&mobile={mobile}&otp={otp}"

        url = f"{self.base_url}/v1/user/verify"

        resp = requests.put(url, headers=headers, data=data)
        return resp.json()

    def user_services_enquiry(self, user_code):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "accept": "application/json"
        }

        url = (f"{self.base_url}/v1/user/services/"
            f"user_code:{user_code}?initiator_id={self.initiator_id}"
        )

        resp = requests.get(url, headers=headers)
        return resp.json()

    def get_wallet_balance(self, customer_id_type, customer_id, user_code=None):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "accept": "application/json"
        }

        url = (
            f"{self.base_url}/v2/customers/"
            f"{customer_id_type}:{customer_id}/balance"
            f"?initiator_id={self.initiator_id}"
        )

        if user_code:
            url += f"&user_code={user_code}"

        resp = requests.get(url, headers=headers)
        return resp.json()

    def activate_aeps_service(self, data):
        secret, ts = self.generate_secret()

        url = f"{self.base_url}/v1/user/service/activate"
        print(url)
        headers = {
         "developer_key": self.developer_key,
         "secret-key": secret,
         "secret-key-timestamp": ts,
        #  "accept": "application/json",
        }

        print("=====================header")
        print(headers)

        

        form_data = {
         "initiator_id": self.initiator_id,
         "user_code": data["user_code"],
         "shop_type": data["shop_type"],
         "modelname": data["modelname"],
         "devicenumber": data["devicenumber"],
         "latlong": data["latlong"],
         "aadhar": data["aadhar"],   # Agar EKO docs encrypted maange to yahan self.encrypt_aadhaar(...) use karna
         "account": data["account"],
         "ifsc": data["ifsc"],
         "service_code": data.get("service_code", "43"),
         "address_as_per_proof": json.dumps(data["address_as_per_proof"]),
         "office_address": json.dumps(data["office_address"]),
        }
        print(json.dumps(form_data, indent=4))
        print("Form Data:", form_data)

        encoded = "&".join(f"{k}={v}" for k, v in form_data.items())

        files = {
         "pan_card": (
            data["pan_card"].name,
            data["pan_card"],
            data["pan_card"].content_type,
         ),
         "aadhar_front": (
            data["aadhar_front"].name,
            data["aadhar_front"],
            data["aadhar_front"].content_type,
         ),
         "aadhar_back": (
            data["aadhar_back"].name,
            data["aadhar_back"],
            data["aadhar_back"].content_type,
         ),
        }
        print("Files:", files)

        resp = requests.put(
           url,
           headers=headers,
           data={
            "form-data": encoded
          },
          files=files,
        )

        print("URL:", url)
        print("Status Code:", resp.status_code)
        print("Headers:", resp.headers)
        print("Response:")
        print(resp.text)

        try:
         return resp.json()
        except ValueError:
         return {
            "status_code": resp.status_code,
            "response": resp.text,
        }

    def get_mcc_category(self, user_code):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "accept": "application/json"
        }

        url = (
            f"{self.base_url}/v1/aeps/get-Mcc-Category"
            f"?initiator_id={self.initiator_id}&user_code={user_code}"
        )

        resp = requests.get(url, headers=headers)
        return resp.json()

    def get_states(self, user_code):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "accept": "application/json"
        }

        url = (
            f"{self.base_url}/v1/aeps/get-states"
            f"?initiator_id={self.initiator_id}&user_code={user_code}"
        )

        resp = requests.get(url, headers=headers)
        return resp.json()

    def transaction_inquiry(self, transaction_ref, user_code):
        secret, ts = self.generate_secret()

        headers = {
            "developer_key": self.developer_key,
            "secret-key": secret,
            "secret-key-timestamp": ts,
            "accept": "application/json",
        }

        url = (
            f"{self.v3_base_url}/v3/tools/reference/transaction/{transaction_ref}"
            f"?initiator_id={self.initiator_id}&user_code={user_code}"
        )

        resp = requests.get(url, headers=headers)
        return resp.json()

    # def get_settlement_accounts(self, user_code):
    #     secret, ts = self.generate_secret()

    #     headers = {
    #         "developer_key": self.developer_key,
    #         "secret-key": secret,
    #         "secret-key-timestamp": ts,
    #         "accept": "application/json",
    #     }

    #     url = (
    #         f"{self.v3_base_url}/v3/user/payment/aeps/settlement/account/{user_code}"
    #         f"?initiator_id={self.initiator_id}"
    #     )

    #     resp = requests.get(url, headers=headers)
    #     return resp.json()

    def build_callback_allow_response(self, detail):
        secret, ts = self.generate_secret()

        request_hash_params = detail.get("request_hash_params", [])
        tx_data = detail.get("data", {})

        response = {
            "action": "go",
            "allow": True,
            "secret_key_timestamp": ts,
            "secret_key": secret,
        }

        if request_hash_params:
            concat = ts + "".join(str(tx_data.get(p, "")) for p in request_hash_params)
            response["request_hash"] = self.generate_request_hash(ts, concat)

        return response