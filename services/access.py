"""
Single source of truth for "which services can this user use".
(Ported from kwikinstape; categories are resolved by NAME here because
PeOne's ServiceCategory ids differ from kwikinstape's.)

Retailers get only the services (subcategories) selected for them in user
create/edit (`users.UserService`). An explicit revoke in
`UserServicePermission` (is_active / can_view / can_use = False) always wins.
Other roles are not restricted here.
"""
from rest_framework.permissions import BasePermission

RESTRICTED_ROLES = {"retailer"}

# ServiceCategory names (must match services_servicecategory.name, case-insensitive)
CATEGORY_RECHARGE = "Recharge"
CATEGORY_DTH = "DTH/Cable Recharge"
CATEGORY_VENDOR_PAYMENT = "Vendor Payment"
CATEGORY_DMT = "DMT"
CATEGORY_BILL_PAYMENT = "Bill Payment"
CATEGORY_AEPS = "AEPS"

# bbps operator_type -> (category, subcategory name)
OPERATOR_TYPE_SERVICE = {
    "prepaid": (CATEGORY_RECHARGE, "Mobile Prepaid"),
    "postpaid": (CATEGORY_RECHARGE, "Mobile Postpaid"),
    "dth": (CATEGORY_DTH, "DTH Recharge"),
    "cable": (CATEGORY_DTH, "Cable TV"),
}


# Permission page checkboxes -> retailer DMT actions (view action name -> codename)
DMT_ACTION_PERMS = {
    # sender / customer onboarding
    "onboard_sender": "add_dmtsenderprofile",
    "onboard_user": "add_dmtsenderprofile",
    "create_customer": "add_dmtsenderprofile",
    "verify_customer": "add_dmtsenderprofile",
    "resend_otp": "add_dmtsenderprofile",
    "biometric_kyc": "add_dmtsenderprofile",
    "verify_kyc_otp": "add_dmtsenderprofile",
    "customer_details": "view_dmtsenderprofile",
    "get_sender_profile": "view_dmtsenderprofile",
    # beneficiary
    "add_recipient": "add_dmtrecipient",
    "get_recipient_list": "view_dmtrecipient",
    # money transfer
    "send_transaction_otp": "add_dmttransaction",
    "initiate_with_wallet": "add_dmttransaction",
    "initiate_transaction": "add_dmttransaction",
    "report": "view_dmttransaction",
    "summary": "view_dmttransaction",
    "check_status": "view_dmttransaction",
}
DMT_RETAILER_PERMS = sorted(set(DMT_ACTION_PERMS.values()))


def category_id(category):
    """Accept a category id or name; return the id (None if no such category)."""
    if category is None or isinstance(category, int):
        return category
    from services.models import ServiceCategory

    return (
        ServiceCategory.objects.filter(name__iexact=category)
        .values_list("id", flat=True)
        .first()
    )


def has_perm_codename(user, codename):
    return user.user_permissions.filter(codename=codename).exists()


def is_restricted(user):
    return bool(
        user and user.is_authenticated
        and (getattr(user, "role", "") or "").lower() in RESTRICTED_ROLES
    )


def _revoked(user):
    """(category_ids, subcategory_ids) explicitly revoked for this user."""
    from services.models import UserServicePermission

    cats, subs = set(), set()
    for p in UserServicePermission.objects.filter(user=user):
        if p.is_active and p.can_view and p.can_use:
            continue
        if p.service_category_id:
            cats.add(p.service_category_id)
        if p.service_subcategory_id:
            subs.add(p.service_subcategory_id)
    return cats, subs


def allowed_subcategory_ids(user):
    """Set of usable subcategory ids, or None when the user is unrestricted."""
    if not is_restricted(user):
        return None
    from users.models import UserService

    revoked_cats, revoked_subs = _revoked(user)
    # No DMT checkbox ticked on the Permission page -> no DMT at all
    if not user.user_permissions.filter(codename__in=DMT_RETAILER_PERMS).exists():
        dmt_id = category_id(CATEGORY_DMT)
        if dmt_id:
            revoked_cats.add(dmt_id)
    rows = UserService.objects.filter(
        user=user,
        is_active=True,
        service__is_active=True,
        service__category__is_active=True,
    ).values_list("service_id", "service__category_id")
    return {
        sub_id for sub_id, cat_id in rows
        if sub_id not in revoked_subs and cat_id not in revoked_cats
    }


def allowed_category_ids(user):
    """Set of usable category ids, or None when the user is unrestricted."""
    sub_ids = allowed_subcategory_ids(user)
    if sub_ids is None:
        return None
    from services.models import ServiceSubCategory

    return set(
        ServiceSubCategory.objects.filter(id__in=sub_ids)
        .values_list("category_id", flat=True)
    )


def can_use_category(user, category):
    allowed = allowed_category_ids(user)
    return allowed is None or category_id(category) in allowed


def can_use_operator_type(user, operator_type):
    """Check a bbps operator_type at subcategory level when the subcategory exists."""
    if not is_restricted(user):
        return True
    mapping = OPERATOR_TYPE_SERVICE.get((operator_type or "").lower())
    if not mapping:
        return can_use_category(user, CATEGORY_BILL_PAYMENT)

    from services.models import ServiceSubCategory

    category, sub_name = mapping
    sub = ServiceSubCategory.objects.filter(
        category_id=category_id(category), name__iexact=sub_name
    ).first()
    if sub:
        return sub.id in allowed_subcategory_ids(user)
    return can_use_category(user, category)


class HasServiceAccess(BasePermission):
    """
    Blocks a restricted user from a service they were not given.

    The view sets `service_category_id` (id or category name), or defines
    `check_service_access(request) -> bool` for finer checks.
    Optional `action_perms = {action: codename}` also requires that
    Permission-page checkbox for the action.
    Anonymous requests are left to the view's other permission classes.
    """
    message = "Ye service aapke account ke liye enabled nahi hai. Admin se contact karein."

    def has_permission(self, request, view):
        user = request.user
        if not is_restricted(user):
            return True
        checker = getattr(view, "check_service_access", None)
        if checker:
            allowed = checker(request)
        else:
            category = getattr(view, "service_category_id", None)
            allowed = category is None or can_use_category(user, category)
        if not allowed:
            return False
        codename = (getattr(view, "action_perms", None) or {}).get(getattr(view, "action", None))
        if codename and not has_perm_codename(user, codename):
            self.message = "Aapko is kaam ki permission nahi hai. Admin se contact karein."
            return False
        return True
