"""AEPS transaction report API used by frontend /reports/aepsreport.

GET /apis/aeps/transaction/report/?status=success&type=1&search=...&start_date=YYYY-MM-DD&end_date=YYYY-MM-DD
"""
import logging

from django.db.models import Q
from rest_framework import viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from users.models import User
from .models import AEPSTransaction, AEPSBank

logger = logging.getLogger(__name__)

# Eko service_type -> frontend type code (see reports/aepsreport getTransactionTypeLabel)
EKO_TO_UI_TYPE = {2: "1", 3: "2", 4: "3", 5: "4"}
UI_TO_EKO_TYPE = {v: k for k, v in EKO_TO_UI_TYPE.items()}

TX_STATUS_LABEL = {
    0: "success",
    1: "failed",
    2: "pending",
    3: "refund pending",
    4: "refunded",
    5: "hold",
}
# Frontend status filter values -> tx_status codes
STATUS_FILTER = {
    "success": [0],
    "failed": [1],
    "pending": [2, 5],
    "processing": [2, 3],
    "refunded": [4],
}


def get_visible_user_ids(user):
    """Retailer sees own; master/dealer/admin see their full downline; superadmin sees all."""
    if user.role == "superadmin" or user.is_superuser:
        return None

    ids = {user.id}
    frontier = [user.id]
    while frontier:
        children = list(
            User.objects.filter(parent_user_id__in=frontier)
            .exclude(id__in=ids)
            .values_list("id", flat=True)
        )
        ids.update(children)
        frontier = children
    return ids


class AEPSReportViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]

    @action(detail=False, methods=["get"])
    def report(self, request):
        try:
            qs = AEPSTransaction.objects.select_related("user").order_by("-created_at")

            visible_ids = get_visible_user_ids(request.user)
            if visible_ids is not None:
                qs = qs.filter(user_id__in=visible_ids)

            status_param = (request.GET.get("status") or "").lower()
            if status_param in STATUS_FILTER:
                qs = qs.filter(tx_status__in=STATUS_FILTER[status_param])

            type_param = request.GET.get("type")
            if type_param in UI_TO_EKO_TYPE:
                qs = qs.filter(service_type=UI_TO_EKO_TYPE[type_param])

            start_date = request.GET.get("start_date")
            end_date = request.GET.get("end_date")
            if start_date:
                qs = qs.filter(created_at__date__gte=start_date)
            if end_date:
                qs = qs.filter(created_at__date__lte=end_date)

            search = (request.GET.get("search") or "").strip()
            if search:
                qs = qs.filter(
                    Q(customer_name__icontains=search)
                    | Q(client_ref_id__icontains=search)
                    | Q(eko_tid__icontains=search)
                    | Q(bank_ref_num__icontains=search)
                    | Q(aadhaar_masked__icontains=search)
                    | Q(user__username__icontains=search)
                )

            bank_names = dict(AEPSBank.objects.values_list("bank_code", "bank_name"))

            data = []
            for txn in qs:
                data.append({
                    "id": txn.id,
                    "transaction_id": txn.client_ref_id or txn.eko_tid,
                    "receipt_no": txn.eko_tid or txn.client_ref_id,
                    "aadhaar_number": txn.aadhaar_masked or "XXXX-XXXX-XXXX",
                    "customer_name": txn.customer_name or "N/A",
                    "bank_name": bank_names.get(txn.bank_code, txn.bank_code or "N/A"),
                    "bank_iin": txn.bank_code,
                    "rrn": txn.bank_ref_num,
                    "amount": str(txn.amount),
                    "fee": "0",
                    "tax": str(txn.tds or 0),
                    "commission": str(txn.commission or 0),
                    "customer_balance": txn.customer_balance,
                    "transaction_type": EKO_TO_UI_TYPE.get(txn.service_type, "7"),
                    "status": TX_STATUS_LABEL.get(txn.tx_status, "pending"),
                    "status_message": txn.message,
                    "created_at": txn.created_at.isoformat(),
                    "transaction_date": txn.created_at.isoformat(),
                    "merchant_id": txn.user_code,
                    "agent_id": txn.user.role_uid if txn.user else "",
                    "agent_name": txn.user.username if txn.user else txn.merchant_name,
                })

            return Response({
                "count": len(data),
                "results": {"status": 0, "data": data},
            })
        except Exception as e:
            logger.exception("AEPS report error")
            return Response({"status": 1, "message": str(e)}, status=400)
