"""
Map a ServiceSubCategory name to the Eko operator_type(s) stored on bbps.Operator
(operator_type values come from `manage.py sync_eko_operators`).

Order matters: more specific keywords first ("municipal tax" before "tax",
"lpg" before "gas", "prepaid/postpaid" before "prepaid").
"""

KEYWORD_OPERATOR_TYPES = [
    ("prepaid/postpaid", ["prepaid", "postpaid"]),
    ("prepaid", ["prepaid"]),
    ("postpaid", ["postpaid"]),
    ("dth", ["dth"]),
    ("cable", ["cable"]),
    ("electricity", ["electricity"]),
    ("water", ["water"]),
    ("lpg", ["lpg"]),
    ("gas", ["gas"]),
    ("broadband", ["broadband"]),
    ("landline", ["landline"]),
    ("insurance", ["insurance"]),  # before "emi": "premium" contains "emi"
    ("loan", ["loan"]),
    ("emi", ["loan"]),
    ("fastag", ["fastag"]),
    ("credit card", ["credit"]),
    ("municipal tax", ["municipal_tax"]),
    ("municipal service", ["municipal_services"]),
    ("housing society", ["society"]),
    ("society", ["society"]),
    ("ott", ["ott"]),
    ("subscription2", ["subscription_2"]),
    ("education", ["education"]),
    ("club", ["clubs"]),
    ("hospital", ["hospital"]),
    ("insurance", ["insurance"]),
    ("tax", ["tax"]),
]


def operator_types_for_subcategory(name):
    """Return the operator_type list for a subcategory name ([] when unknown)."""
    text = (name or "").lower()
    for keyword, types in KEYWORD_OPERATOR_TYPES:
        if keyword in text:
            return types
    return []
