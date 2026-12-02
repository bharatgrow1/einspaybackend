ROLE_ORDER = {
    "superadmin": 0,
    "admin": 1,
    "master": 2,
    "dealer": 3,
    "retailer": 4,
}

ROLE_CHAIN = {
    "admin": [],
    "master": ["admin"],
    "dealer": ["admin", "master"],
    "retailer": ["admin", "master", "dealer"],
}



class EkoAnalyzer:

    # Eko tx_status: 0 = success, 1 = failed, 2 = initiated (kept as success
    # for payouts, as before), 3/4/5 = refund pending/refunded/hold -> review
    SUCCESS = [0, '0', 2, '2', 'SUCCESS']
    FAILED  = [1, '1', 'FAILED']

    @staticmethod
    def _first_present(source, keys):
        # `or` chaining skipped a legitimate 0 ("success"); check for presence instead
        for key in keys:
            if isinstance(source, dict) and source.get(key) not in (None, ""):
                return source.get(key)
        return None

    @classmethod
    def analyze(cls, response):

        if not response or not isinstance(response, dict):
            return "admin_review"

        keys = ("txstatus", "tx_status", "response_status", "status_code")
        status = cls._first_present(response, keys)
        if status is None:
            # Eko puts tx_status inside "data" for BBPS / recharge responses
            status = cls._first_present(response.get("data"), keys)
        if status is None and response.get("response_status_id") in (0, "0"):
            status = 0

        if isinstance(status, str):
            status = status.strip().upper()

        if status in cls.SUCCESS:
            return "success"

        if status in cls.FAILED:
            return "failed"

        return "admin_review"
