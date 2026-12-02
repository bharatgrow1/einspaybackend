from rest_framework import viewsets, status, filters
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
import logging
from decimal import Decimal
from django.utils import timezone
from rest_framework.pagination import PageNumberPagination
from django.db.models import Q
from django.contrib.auth import get_user_model
from django.db import models
from rest_framework.permissions import IsAdminUser
from dmt.permissions import IsSuperAdmin, IsAdminRole
from services.access import HasServiceAccess, CATEGORY_DMT, DMT_ACTION_PERMS, can_use_category
User = get_user_model()
from commission.models import UserCommissionPlan, CommissionPlan
from django.db import transaction
from rest_framework import status
from django.forms.models import model_to_dict
import json

from .services.dmt_manager import dmt_manager
from .serializers import (
    DMTOnboardSenderSerializer,   # <-- ye line add karo
    DMTOnboardSerializer, DMTGetProfileSerializer, DMTBiometricKycSerializer,
    DMTKycOTPVerifySerializer, DMTAddRecipientSerializer, DMTGetRecipientsSerializer,
    DMTSendTxnOTPSerializer, DMTInitiateTransactionSerializer, DMTCreateCustomerSerializer,
    DMTVerifyCustomerSerializer, DMTResendOTPSerializer, EkoBankSerializer, 
    DMTTransactionInquirySerializer, DMTRefundSerializer, DMTRefundOTPResendSerializer, 
    DMTWalletTransactionSerializer, EKOChargeConfigSerializer, DMTChargeSchemeSerializer,
    DMTChargeSchemeCreateSerializer, ChargePreviewSerializer, 
)

from .models import EkoBank, DMTTransaction, EKOChargeConfig, DMTChargeScheme

logger = logging.getLogger(__name__)




class DMTOnboardViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny, HasServiceAccess]
    service_category_id = CATEGORY_DMT
    action_perms = DMT_ACTION_PERMS


    @action(detail=False, methods=['post'])
    def onboard_sender(self, request):
        """
        Onboard Sender
        POST /api/dmt/onboard/onboard_sender/
        """
        serializer = DMTOnboardSenderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            response = dmt_manager.onboard_sender(
                customer_mobile=data['customer_id'],
                name=data['name'],
                dob=data['dob'],
                residence_address=data['residence_address'],
                client_ref_id=data.get('client_ref_id')
            )

            if response.get('status') != 0:
                return Response(response)

            address = data['residence_address']
            name_parts = data['name'].split(' ', 1)

            user, created = User.objects.get_or_create(
                phone_number=data['customer_id'],
                defaults={
                    "username": data['customer_id'],
                    "first_name": name_parts[0],
                    "last_name": name_parts[1] if len(name_parts) > 1 else '',
                    "date_of_birth": data['dob'],
                    "role": "customer",
                    "address": address.get('line'),
                    "city": address.get('city'),
                    "state": address.get('state'),
                    "pincode": address.get('pincode'),
                    "created_by": request.user if request.user.is_authenticated else None,
                    "parent_user": request.user if request.user.is_authenticated else None,
                }
            )
            if created:
                user.set_unusable_password()
                user.save()

            response['customer_created'] = created
            response['customer_id'] = user.id

        return Response(response)

    
    @action(detail=False, methods=['post'])
    def onboard_user(self, request):
      """
      User Onboarding
      POST /api/dmt/onboard/onboard_user/
      """
      serializer = DMTOnboardSerializer(data=request.data)
      serializer.is_valid(raise_exception=True)

      data = serializer.validated_data

      with transaction.atomic():

        # EKO API Call
        response = dmt_manager.onboard_user(data)

        print(response)

        # Sirf in cases me customer create hoga
        is_success = (
        response.get("status") == 0 or
        response.get("message") == "This user already exist"
        )

        if not is_success:
         return Response(response)

        address = data.get("residence_address", {})

        user, created = User.objects.get_or_create(
        phone_number=data["mobile"],
        defaults={
          "username": data["mobile"],
          "email": data.get("email"),
          "first_name": data.get("first_name"),
          "last_name": data.get("last_name"),
          "pan_number": data.get("pan_number"),
          "date_of_birth": data.get("dob"),
          "role": "customer",
          "business_name": data.get("shop_name"),
          "address": address.get("line"),
          "city": address.get("city"),
          "state": address.get("state"),
          "pincode": address.get("pincode"),
          "created_by": request.user,
          "parent_user": request.user,
         }
        )

        if created:
          user.set_unusable_password()
          user.save()

        # EKO se aaya user_code
        eko_user_code = response.get("data", {}).get("user_code")

        if eko_user_code:
          user.user_code = eko_user_code
          user.save(update_fields=["user_code"])

        response["customer_created"] = created
        response["customer_id"] = user.id

        return Response(response)
    

    @action(detail=False, methods=["get"], url_path="customer-details",
            permission_classes=[IsAuthenticated, HasServiceAccess])
    def customer_details(self, request):
      mobile = request.query_params.get("mobile")

      if not mobile:
        return Response({
            "status": False,
            "message": "mobile is required"
        }, status=400)

      try:
        customer = User.objects.get(phone_number=mobile)

        # Only what the DMT screen needs - never return password hash / KYC / bank data
        data = {
            "id": customer.id,
            "first_name": customer.first_name,
            "last_name": customer.last_name,
            "phone_number": customer.phone_number,
            "role": customer.role,
            "eko_biometric_kyc": customer.eko_biometric_kyc,
            "services": list(customer.services.values_list("id", flat=True)),
        }

        return Response({
            "status": True,
            "message": "Customer found",
            "data": data
        })

      except User.DoesNotExist:
        return Response({
            "status": False,
            "message": "Customer not found"
        }, status=404)


class DMTCustomerVerificationViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny, HasServiceAccess]
    service_category_id = CATEGORY_DMT
    action_perms = DMT_ACTION_PERMS
    
    @action(detail=False, methods=['post'])
    def verify_customer(self, request):
        """
        Verify Customer with OTP
        POST /api/dmt/verification/verify_customer/
        """
        try:
            serializer = DMTVerifyCustomerSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            
            response = dmt_manager.verify_customer_identity(
                serializer.validated_data['customer_mobile'],
                serializer.validated_data['otp'],
                serializer.validated_data['otp_ref_id']
            )
            
            return Response(response)
            
        except Exception as e:
            logger.error(f"Verify customer error: {str(e)}")
            return Response({
                "status": 1,
                "message": f"Failed to verify customer: {str(e)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    @action(detail=False, methods=['post'])
    def resend_otp(self, request):
        """
        Resend OTP for verification
        POST /api/dmt/verification/resend_otp/
        """
        try:
            serializer = DMTResendOTPSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            
            response = dmt_manager.resend_otp(
                serializer.validated_data['customer_mobile']
            )
            
            return Response(response)
            
        except Exception as e:
            logger.error(f"Resend OTP error: {str(e)}")
            return Response({
                "status": 1,
                "message": f"Failed to resend OTP: {str(e)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    


class DMTCustomerViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny, HasServiceAccess]
    service_category_id = CATEGORY_DMT
    action_perms = DMT_ACTION_PERMS
    
    @action(detail=False, methods=['post'])
    def create_customer(self, request):
        """
        Create Customer for DMT
        POST /api/dmt/customer/create_customer/
        
        Call this when Get Sender Profile returns "Customer Not Enrolled"
        """
        try:
            serializer = DMTCreateCustomerSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            
            response = dmt_manager.create_customer(serializer.validated_data)
            
            return Response(response)
            
        except Exception as e:
            logger.error(f"Create customer error: {str(e)}")
            return Response({
                "status": 1,
                "message": f"Failed to create customer: {str(e)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)

     
    
        

class DMTProfileViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny, HasServiceAccess]
    service_category_id = CATEGORY_DMT
    action_perms = DMT_ACTION_PERMS
    
    

    @action(detail=False, methods=['post'])
    def get_sender_profile(self, request):
        """
        Get Sender Profile
        POST /api/dmt/profile/get_sender_profile/
        """
        serializer = DMTGetProfileSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        response = dmt_manager.get_sender_profile(
            serializer.validated_data['customer_mobile']
        )
        return Response(response)


class DMTKYCViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny, HasServiceAccess]
    service_category_id = CATEGORY_DMT
    action_perms = DMT_ACTION_PERMS
    
    @action(detail=True, methods=['post'], url_path='biometric_kyc')
    def biometric_kyc(self, request, pk=None):
        """
        Sender eKYC (Biometric)
        POST /api/dmt/kyc/<customer_id>/biometric_kyc/
        """
        aadhar = request.data.get("aadhar")
        piddata = request.data.get("piddata")
        client_ref_id = request.data.get("client_ref_id")

        if not aadhar or not piddata:
            return Response({
                "status": 1,
                "message": "aadhar and piddata are required"
            }, status=status.HTTP_400_BAD_REQUEST)

        response = dmt_manager.sender_biometric_ekyc(pk, aadhar, piddata, client_ref_id)
        return Response(response)
    
    @action(detail=False, methods=['post'])
    def verify_kyc_otp(self, request):
        """
        Validate eKYC OTP
        POST /api/dmt/kyc/verify_kyc_otp/
        """
        serializer = DMTKycOTPVerifySerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        response = dmt_manager.validate_sender_ekyc_otp(
            data['customer_id'],
            data['otp'],
            data['otp_ref_id'],
            data['kyc_request_id'],
            data.get('client_ref_id')
        )
        return Response(response)

class DMTRecipientViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated, HasServiceAccess]
    service_category_id = CATEGORY_DMT
    action_perms = DMT_ACTION_PERMS
    
    @action(detail=False, methods=['post'])
    def add_recipient(self, request):
        """
        Add Recipient
        POST /api/dmt/recipient/add_recipient/
        """
        serializer = DMTAddRecipientSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        response = dmt_manager.add_recipient(
            customer_id=serializer.validated_data['customer_id'],
            recipient_data=serializer.validated_data,
            user=request.user 
        )
        return Response(response)
    
    @action(detail=False, methods=['post'])
    def get_recipient_list(self, request):
        """
        Get Recipient List
        POST /api/dmt/recipient/get_recipient_list/
        """
        serializer = DMTGetRecipientsSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        response = dmt_manager.get_recipient_list(
            serializer.validated_data['customer_id']
        )
        return Response(response)

class DMTTransactionViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated, HasServiceAccess]
    service_category_id = CATEGORY_DMT
    action_perms = DMT_ACTION_PERMS

    def check_service_access(self, request):
        # Old transaction history stays visible even after DMT is removed
        if self.action in ('report', 'summary'):
            return True
        return can_use_category(request.user, CATEGORY_DMT)


    
    @action(detail=False, methods=['post'])
    def send_transaction_otp(self, request):
        """
        Send Transaction OTP
        POST /api/dmt/transaction/send_transaction_otp/
        """
        serializer = DMTSendTxnOTPSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        response = dmt_manager.send_transaction_otp(
            serializer.validated_data['customer_id'],
            serializer.validated_data['recipient_id'],
            serializer.validated_data['amount']
        )
        return Response(response)


    @action(detail=False, methods=['post'], permission_classes=[IsAuthenticated, HasServiceAccess])
    def initiate_with_wallet(self, request):
        """
        Initiate DMT transaction with wallet payment
        POST /api/dmt/transaction/initiate_with_wallet/
        """
        try:
            serializer = DMTWalletTransactionSerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            
            user = request.user
            
            result = dmt_manager.initiate_transaction_with_wallet(
                user=user,
                transaction_data=serializer.validated_data
            )
            
            return Response(result)
            
        except Exception as e:
            logger.error(f"DMT wallet payment error: {str(e)}")
            return Response({
                "status": 1,
                "message": f"Failed to process DMT payment: {str(e)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)
    
    @action(detail=False, methods=['post'])
    def initiate_transaction(self, request):
        logger.info(f"Initiating transaction for customer_id: {request.data.get('customer_id')}")
        """
        Initiate Transaction
        POST /api/dmt/transaction/initiate_transaction/
        """
        serializer = DMTInitiateTransactionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        response = dmt_manager.initiate_transaction(
            serializer.validated_data['customer_id'],
            serializer.validated_data['recipient_id'],
            serializer.validated_data['amount'],
            serializer.validated_data['otp'],
            serializer.validated_data['otp_ref_id']
        )
        priint(f"Transaction initiation response: {response}")
        return Response(response)
    


    @staticmethod
    def get_all_child_users(user):
        users = [user]

        def recurse(parent):
            children = User.objects.filter(parent_user=parent)
            for child in children:
                users.append(child)
                recurse(child)

        recurse(user)
        return users

    
    @action(detail=False, methods=['get'])
    def report(self, request):
        """
        Simple DMT Report - Everyone sees their hierarchy
        GET /api/dmt/transaction/report/?status=success&start_date=2024-01-01
        """
        try:
            allowed_users = self.get_all_child_users(request.user)
            
            queryset = DMTTransaction.objects.filter(
                user__in=allowed_users
            ).order_by('-initiated_at')
            
            status = request.GET.get('status')
            if status:
                queryset = queryset.filter(status=status)
            
            start_date = request.GET.get('start_date')
            end_date = request.GET.get('end_date')
            if start_date:
                queryset = queryset.filter(initiated_at__date__gte=start_date)
            if end_date:
                queryset = queryset.filter(initiated_at__date__lte=end_date)
            
            search = request.GET.get('search')
            if search:
                queryset = queryset.filter(
                    Q(recipient_name__icontains=search) |
                    Q(recipient_account__icontains=search) |
                    Q(eko_tid__icontains=search)
                )
            
            paginator = PageNumberPagination()
            paginator.page_size = 20
            page = paginator.paginate_queryset(queryset, request)
            
            data = []
            for txn in page:
                data.append({
                    'id': txn.id,
                    'transaction_id': txn.transaction_id,
                    'date': txn.initiated_at.strftime('%d-%m-%Y %H:%M'),
                    'user': txn.user.username,
                    'recipient_name': txn.recipient_name,
                    'account': f"****{txn.recipient_account[-4:]}" if txn.recipient_account else "",
                    'ifsc': txn.recipient_ifsc,
                    'amount': str(txn.amount),
                    'status': txn.status,
                    'eko_tid': txn.eko_tid,
                    'client_ref_id': txn.client_ref_id,
                    'bank_ref': txn.eko_bank_ref_num,
                    'sender_mobile': txn.sender_mobile
                })
            
            return paginator.get_paginated_response({
                'status': 0,
                'data': data
            })
            
        except Exception as e:
            logger.error(f"DMT report error: {str(e)}")
            return Response({
                'status': 1,
                'message': str(e)
            }, status=400)
    
    @action(detail=False, methods=['get'])
    def summary(self, request):
        """
        Simple Summary for dashboard
        GET /api/dmt/transaction/summary/
        """
        try:
            allowed_users = self.get_all_child_users(request.user)
            
            queryset = DMTTransaction.objects.filter(user__in=allowed_users)
            
            today = timezone.now().date()
            today_qs = queryset.filter(initiated_at__date=today)
            
            summary = {
                'total_count': queryset.count(),
                'total_amount': float(queryset.aggregate(
                    total=models.Sum('amount')
                )['total'] or 0),
                'today_count': today_qs.count(),
                'today_amount': float(today_qs.aggregate(
                    total=models.Sum('amount')
                )['total'] or 0),
                'success_count': queryset.filter(status='success').count(),
                'failed_count': queryset.filter(status='failed').count(),
                'pending_count': queryset.filter(status__in=['initiated', 'processing']).count(),
            }
            
            return Response({
                'status': 0,
                'data': summary
            })
            
        except Exception as e:
            logger.error(f"DMT summary error: {str(e)}")
            return Response({
                'status': 1,
                'message': str(e)
            }, status=400)
    

class BankViewSet(viewsets.ModelViewSet):
    queryset = EkoBank.objects.all().order_by("bank_name")
    serializer_class = EkoBankSerializer
    lookup_field = "bank_id"

    filter_backends = [filters.SearchFilter]
    search_fields = ['bank_name', 'bank_code']



class DMTTransactionInquiryViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny, HasServiceAccess]
    service_category_id = CATEGORY_DMT
    action_perms = DMT_ACTION_PERMS
    
    @action(detail=False, methods=['post'])
    def check_status(self, request):

        try:
            serializer = DMTTransactionInquirySerializer(data=request.data)
            serializer.is_valid(raise_exception=True)
            
            response = dmt_manager.transaction_inquiry(
                serializer.validated_data['inquiry_id'],
                serializer.validated_data.get('is_client_ref_id', False)
            )
            
            return Response(response)
            
        except Exception as e:
            logger.error(f"Transaction inquiry error: {str(e)}")
            return Response({
                "status": 1,
                "message": f"Failed to check transaction status: {str(e)}"
            }, status=status.HTTP_500_INTERNAL_SERVER_ERROR)



class DMTRefundViewSet(viewsets.ViewSet):
    permission_classes = [AllowAny]

    @action(detail=False, methods=['post'])
    def refund(self, request):
        """Refund Payment"""
        serializer = DMTRefundSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        tid = serializer.validated_data['tid']
        otp = serializer.validated_data['otp']
        
        response = dmt_manager.refund_transaction(tid, otp)
        return Response(response)

    @action(detail=False, methods=['post'])
    def resend_otp(self, request):
        """
        Resend Refund OTP
        POST /api/dmt/refund/resend_otp/
        """
        serializer = DMTRefundOTPResendSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        tid = serializer.validated_data['tid']

        response = dmt_manager.resend_refund_otp(tid)

        return Response(response)  
    

class DMTChargeAdminViewSet(viewsets.ViewSet):
    permission_classes = [IsAuthenticated]
    
    def get_permissions(self):
        if self.action in ['create_plan', 'create_charge_scheme', 'activate_scheme']:
            return [IsSuperAdmin()]   # only superadmin create kare
        return [IsAuthenticated()]   # 🔥 sab login users access kare
    
    
    @action(detail=False, methods=['get'])
    def eko_charges(self, request):
        """Get all EKO charges (for dropdown)"""
        charges = EKOChargeConfig.objects.all()
        
        ranges = []
        for charge in charges:
            ranges.append({
                'id': charge.id,
                'amount_from': str(charge.amount_from),
                'amount_to': str(charge.amount_to),
                'display': f"₹{charge.amount_from} - ₹{charge.amount_to}",
                'eko_commission': str(charge.commission_after_tds)
            })
        
        return Response({
            'status': 0,
            'data': ranges
        })
    
    @action(detail=False, methods=['get'])
    def eko_charge_detail(self, request):
        """Get EKO charge for specific amount range"""
        amount_from = request.GET.get('amount_from')
        amount_to = request.GET.get('amount_to')
        
        if not amount_from or not amount_to:
            return Response({
                'status': 1,
                'message': 'amount_from and amount_to are required'
            }, status=400)
        
        try:
            charge = EKOChargeConfig.objects.get(
                amount_from=amount_from,
                amount_to=amount_to
            )
            serializer = EKOChargeConfigSerializer(charge)
            return Response({
                'status': 0,
                'data': serializer.data
            })
        except EKOChargeConfig.DoesNotExist:
            return Response({
                'status': 1,
                'message': 'Charge not found for this range'
            }, status=404)
    
    # Same rules as BBPS / recharge operator commissions: each role splits its
    # own pool among the roles below it, and keeps whatever it doesn't give.
    SHARE_FIELDS = ['admin_percentage', 'master_percentage', 'dealer_percentage', 'retailer_percentage']
    SHARE_EDITABLE = {
        'superadmin': SHARE_FIELDS,
        'admin': ['master_percentage', 'dealer_percentage', 'retailer_percentage'],
        'master': ['dealer_percentage', 'retailer_percentage'],
    }
    SCHEME_FIELDS = ['name', 'plan', 'amount_from', 'amount_to', 'charge_type',
                     'percentage_charge', 'flat_charge', 'superadmin_percentage']

    def _user_plan(self, user):
        assignment = UserCommissionPlan.objects.filter(user=user, is_active=True).first()
        return assignment.commission_plan if assignment else None

    def _can_view_plan(self, user, plan):
        # superadmin/admin/master pick any plan in the panel, like BBPS commissions
        if user.role in self.SHARE_EDITABLE:
            return True
        return plan is not None and plan == self._user_plan(user)

    def ensure_plan_schemes(self, plan):
        """
        Give the plan a slab for every amount range another plan already has,
        so a newly created plan isn't empty. Charges and superadmin % are copied,
        the rest of the share goes to admin; master/dealer/retailer start at 0.
        """
        existing = set(
            DMTChargeScheme.objects.filter(plan=plan).values_list('amount_from', 'amount_to')
        )
        sources = (
            DMTChargeScheme.objects
            .filter(is_active=True)
            .exclude(plan=plan)
            .order_by('plan_id', 'amount_from', 'id')
        )

        new_rows = []
        for source in sources:
            key = (source.amount_from, source.amount_to)
            if key in existing:
                continue
            existing.add(key)
            new_rows.append(DMTChargeScheme(
                name=source.name,
                plan=plan,
                amount_range=source.amount_range,
                amount_from=source.amount_from,
                amount_to=source.amount_to,
                eko_commission=source.eko_commission,
                charge_type=source.charge_type,
                percentage_charge=source.percentage_charge,
                flat_charge=source.flat_charge,
                admin_percentage=sum(getattr(source, f) for f in self.SHARE_FIELDS),
                superadmin_percentage=source.superadmin_percentage,
                is_active=True,
            ))

        if new_rows:
            # bulk_create skips save(); the totals are copied from valid rows
            DMTChargeScheme.objects.bulk_create(new_rows)

    @action(detail=False, methods=['get'])
    def charge_schemes(self, request):
        """
        GET ?plan=<id>  -> slabs of that plan (superadmin/admin/master)
        GET             -> superadmin: all plans, others: their assigned plan
        """
        user = request.user
        plan_id = request.query_params.get('plan') or request.query_params.get('plan_id')

        schemes = DMTChargeScheme.objects.select_related('plan').filter(is_active=True)

        if plan_id:
            plan = CommissionPlan.objects.filter(id=plan_id).first()
            if not plan or not self._can_view_plan(user, plan):
                return Response({"status": 1, "message": "You cannot view this plan"}, status=403)
            self.ensure_plan_schemes(plan)
            schemes = schemes.filter(plan=plan)
        elif user.role != "superadmin":
            plan = self._user_plan(user)
            schemes = schemes.filter(plan=plan) if plan else DMTChargeScheme.objects.none()

        schemes = schemes.order_by('plan_id', 'amount_from')

        serializer = DMTChargeSchemeSerializer(
            schemes,
            many=True,
            context={"request": request}
        )

        return Response({
            "status": 0,
            "data": serializer.data
        })
    
    @action(detail=False, methods=['post'])
    def create_charge_scheme(self, request):
        """Create new charge scheme (superadmin only)"""
        serializer = DMTChargeSchemeCreateSerializer(
            data=request.data,
            context={"request": request}
        )
        if serializer.is_valid():
            try:
                amount_from = serializer.validated_data['amount_from']
                amount_to = serializer.validated_data['amount_to']
                
                eko_charge = EKOChargeConfig.objects.get(
                    amount_from=amount_from,
                    amount_to=amount_to
                )
                
                scheme = DMTChargeScheme.objects.create(
                    name=serializer.validated_data['name'],
                    plan=serializer.validated_data['plan'],
                    amount_range=f"{amount_from}-{amount_to}",
                    amount_from=amount_from,
                    amount_to=amount_to,
                    eko_commission=eko_charge.commission_after_tds,
                    charge_type=serializer.validated_data['charge_type'],
                    percentage_charge=serializer.validated_data.get('percentage_charge', 0),
                    flat_charge=serializer.validated_data.get('flat_charge', 0),
                    retailer_percentage=serializer.validated_data['retailer_percentage'],
                    dealer_percentage=serializer.validated_data['dealer_percentage'],
                    master_percentage=serializer.validated_data['master_percentage'],
                    admin_percentage=serializer.validated_data['admin_percentage'],
                    superadmin_percentage=serializer.validated_data['superadmin_percentage'],
                    is_active=True
                )
                
                return Response({
                    'status': 0,
                    'message': 'Charge scheme created successfully',
                    'data': DMTChargeSchemeSerializer(scheme).data
                })
                
            except EKOChargeConfig.DoesNotExist:
                return Response({
                    'status': 1,
                    'message': 'EKO charges not found for this amount range'
                }, status=400)
            except Exception as e:
                return Response({
                    'status': 1,
                    'message': str(e)
                }, status=400)
        else:
            return Response({
                'status': 1,
                'message': 'Validation failed',
                'errors': serializer.errors
            }, status=400)
    
    @action(detail=True, methods=['post'])
    def activate_scheme(self, request, pk=None):
        """Activate a scheme (deactivate others for same plan)"""
        try:
            scheme = DMTChargeScheme.objects.get(pk=pk)
            
            DMTChargeScheme.objects.filter(
                plan=scheme.plan,
                amount_from=scheme.amount_from,
                amount_to=scheme.amount_to
            ).update(is_active=False)
            
            scheme.is_active = True
            scheme.save()
            
            return Response({
                'status': 0,
                'message': f'Scheme activated successfully'
            })
            
        except DMTChargeScheme.DoesNotExist:
            return Response({
                'status': 1,
                'message': 'Scheme not found'
            }, status=404)
    
    @action(detail=False, methods=['post'])
    def preview_charge(self, request):
        """Preview charges for an amount"""
        serializer = ChargePreviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        
        amount = serializer.validated_data['amount']
        schemes = serializer.validated_data['schemes']
        
        previews = []
        
        for scheme in schemes:
            distribution = scheme.calculate_charges(amount)
            
            previews.append({
                'scheme_id': scheme.id,
                'scheme_name': scheme.name,
                'plan': scheme.plan.name,
                'amount': str(amount),
                'charges': {
                    'eko_commission': str(distribution['eko_commission']),
                    'superadmin_extra': str(distribution['superadmin_extra']),
                    'total_charges': str(distribution['total_charges']),
                    'net_amount_for_retailer': str(amount - distribution['total_charges'])
                },
                'distribution': {
                    'retailer': {
                        'percentage': str(scheme.retailer_percentage),
                        'amount': str(distribution['retailer_amount'])
                    },
                    'dealer': {
                        'percentage': str(scheme.dealer_percentage),
                        'amount': str(distribution['dealer_amount'])
                    },
                    'master': {
                        'percentage': str(scheme.master_percentage),
                        'amount': str(distribution['master_amount'])
                    },
                    'admin': {
                        'percentage': str(scheme.admin_percentage),
                        'amount': str(distribution['admin_amount'])
                    },
                    'superadmin': {
                        'percentage': str(scheme.superadmin_percentage),
                        'amount': str(distribution['superadmin_amount'])
                    }
                }
            })
        
        return Response({
            'status': 0,
            'data': {
                'amount': str(amount),
                'previews': previews
            }
        })
    
    @action(detail=False, methods=['get'])
    def available_ranges(self, request):
        """Get all available amount ranges for dropdown"""
        ranges = EKOChargeConfig.objects.values('amount_from', 'amount_to').distinct()
        
        data = []
        for r in ranges:
            data.append({
                'value': f"{r['amount_from']}-{r['amount_to']}",
                'display': f"₹{r['amount_from']} - ₹{r['amount_to']}",
                'amount_from': str(r['amount_from']),
                'amount_to': str(r['amount_to'])
            })
        
        return Response({
            'status': 0,
            'data': data
        })
    


    @action(detail=True, methods=['get'])
    def scheme_detail(self, request, pk=None):

        try:
            user = request.user

            scheme = DMTChargeScheme.objects.select_related('plan').get(pk=pk)

            if not self._can_view_plan(user, scheme.plan):
                return Response({
                    "status":1,
                    "message":"You cannot view this scheme"
                },status=403)

            serializer = DMTChargeSchemeSerializer(
                scheme,
                context={"request":request}
            )

            return Response({
                "status":0,
                "data":serializer.data
            })

        except DMTChargeScheme.DoesNotExist:
            return Response({
                "status":1,
                "message":"Scheme not found"
            },status=404)


    @action(detail=True, methods=['put'])
    def update_scheme(self, request, pk=None):

        try:

            with transaction.atomic():
                scheme = DMTChargeScheme.objects.select_for_update().get(pk=pk)
                return self._update_scheme(request, scheme)

        except DMTChargeScheme.DoesNotExist:
            return Response({
                "status":1,
                "message":"Scheme not found"
            },status=404)

    @staticmethod
    def _same_value(scheme, field, value):
        if field == 'plan':
            current = scheme.plan_id
            if isinstance(value, dict):
                value = value.get('id')
        else:
            current = getattr(scheme, field)
        if isinstance(current, Decimal):
            try:
                return Decimal(str(value)) == current
            except Exception:
                return False
        return str(value) == str(current)

    def _update_scheme(self, request, scheme):
        user = request.user
        data = request.data
        editable = self.SHARE_EDITABLE.get(user.role)

        def error(message, code=400):
            return Response({"status": 1, "message": message}, status=code)

        if editable is None:
            return error(f"{user.role} cannot edit DMT commission", 403)

        # Others may resend the whole row; only reject fields they actually changed
        if user.role != 'superadmin':
            for field in self.SCHEME_FIELDS + self.SHARE_FIELDS:
                if field in data and field not in editable and not self._same_value(scheme, field, data[field]):
                    return error(f"{user.role} cannot edit {field}")

        shares = {}
        for field in self.SHARE_FIELDS:
            if field in editable and field in data:
                try:
                    value = Decimal(str(data[field]))
                except Exception:
                    return error(f"{field} must be a number")
                if value < 0:
                    return error(f"{field} cannot be negative")
                shares[field] = value
            else:
                shares[field] = getattr(scheme, field)

        if user.role == 'superadmin':
            distributed = sum(shares.values())
            if distributed > 100:
                return error("Total commission cannot exceed 100%")
            shares['superadmin_percentage'] = Decimal('100') - distributed
            if 'superadmin_percentage' in data:
                try:
                    sent = Decimal(str(data['superadmin_percentage']))
                except Exception:
                    return error("superadmin_percentage must be a number")
                if sent != shares['superadmin_percentage']:
                    return error("Total commission must be 100%")

            payload = {f: data[f] for f in self.SCHEME_FIELDS if f in data}
            if isinstance(payload.get('plan'), dict):
                payload['plan'] = payload['plan'].get('id')
            payload.update({f: str(v) for f, v in shares.items()})

            serializer = DMTChargeSchemeCreateSerializer(
                scheme, data=payload, partial=True, context={"request": request}
            )
            serializer.is_valid(raise_exception=True)
            scheme = serializer.save()
        else:
            # role keeps its pool minus what it hands down, like BBPS
            owner = f"{user.role}_percentage"
            pool_fields = self.SHARE_FIELDS[self.SHARE_FIELDS.index(owner):]
            pool = sum(getattr(scheme, f) for f in pool_fields)
            downline = sum(shares[f] for f in editable)
            if downline > pool:
                return error(f"{user.role.capitalize()} can distribute max {pool}%, but tried {downline}%")
            shares[owner] = pool - downline

            for field, value in shares.items():
                setattr(scheme, field, value)
            scheme.save()

        return Response({
            "status": 0,
            "message": "Scheme updated successfully",
            "data": DMTChargeSchemeSerializer(scheme, context={"request": request}).data
        })
