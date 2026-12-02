from rest_framework.exceptions import ValidationError


def inject_eko_identity(user, validated_data, need_customer_id=True):
    """
    Client se aaya user_code/customer_id kabhi trust mat karo —
    hamesha request.user ke DB record se overwrite karo.
    """
    if not user.user_code:
        raise ValidationError("User is not onboarded on Eko yet.")

    validated_data = dict(validated_data)  # OrderedDict ko mutate karne se bachne ke liye copy
    validated_data["user_code"] = user.user_code

    if need_customer_id:
        if not user.phone_number:
            raise ValidationError("User's phone number is missing.")
        validated_data["customer_id"] = user.phone_number

    return validated_data