"""Admin API: user management, audit trail, support cases.

All endpoints are staff-only via HasRole; every mutation writes an AuditLog.
"""
import logging

from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.exceptions import ValidationError

from apps.accounts.models import AccountStatus, User
from apps.audit.models import AuditLog, StaffRole, SupportCase, SupportCaseStatus
from apps.verification.models import VerificationStatus
from apps.common.pagination import api_response
from apps.common.permissions import HasRole, IsActiveAccount
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.common.schema import created, ok

logger = logging.getLogger(__name__)

ADMIN_ROLES = (StaffRole.SUPER_ADMIN, StaffRole.ADMIN)
SUPPORT_ROLES = ADMIN_ROLES + (StaffRole.SUPPORT_AGENT,)


def _audit(request, action, target_type, target_id, details=None):
    AuditLog.objects.create(
        actor=request.user,
        actor_role=(
            request.user.staff_roles.filter(is_active=True)
            .values_list("role", flat=True).first() or ""
        ),
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        details=details or {},
        request_id=getattr(request, "request_id", ""),
    )


class AdminUserSerializer(serializers.ModelSerializer):
    roles = serializers.SerializerMethodField()
    last_active_at = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id", "email", "status", "is_staff_user", "email_verified_at",
            "phone_verified_at", "date_of_birth", "created_at", "roles",
            "last_active_at",
        )
        read_only_fields = fields

    def get_roles(self, obj):
        return list(obj.staff_roles.filter(is_active=True).values_list("role", flat=True))

    def get_last_active_at(self, obj):
        profile = getattr(obj, "profile", None)
        return profile.last_active_at.isoformat() if profile else None


class AdminUserListView(ApiView):
    permission_classes = [HasRole]
    required_roles = SUPPORT_ROLES

    SORTABLE = {
        "created_at": "created_at",
        "email": "email",
        "status": "status",
        "last_active": "profile__last_active_at",
    }

    @extend_schema(
        responses=ok(
            inline_serializer("AdminUserListData", {"users": AdminUserSerializer(many=True)}),
            "AdminUserListResponse",
        )
    )
    def get(self, request):
        qs = User.objects.select_related("profile").order_by("-created_at")
        email = request.query_params.get("email")
        user_id = request.query_params.get("user_id")
        status_filter = request.query_params.get("status")
        verified = request.query_params.get("verified")
        staff_only = request.query_params.get("staff")
        if email:
            qs = qs.filter(email__icontains=email)
        if user_id:
            qs = qs.filter(id=user_id)
        if status_filter:
            qs = qs.filter(status=status_filter)
        if verified == "true":
            qs = qs.filter(verifications__status=VerificationStatus.APPROVED).distinct()
        elif verified == "false":
            qs = qs.exclude(verifications__status=VerificationStatus.APPROVED).distinct()
        if staff_only == "true":
            qs = qs.filter(is_staff_user=True)
        ordering = self.SORTABLE.get(request.query_params.get("ordering", ""), "-created_at")
        if not ordering.startswith("-"):
            ordering = f"-{ordering}"
        qs = qs.order_by(ordering)
        try:
            limit = min(int(request.query_params.get("limit", 50)), 200)
            offset = max(int(request.query_params.get("offset", 0)), 0)
        except ValueError:
            limit, offset = 50, 0
        total = qs.count()
        return api_response({
            "users": AdminUserSerializer(qs[offset:offset + limit], many=True).data,
            "total": total,
            "limit": limit,
            "offset": offset,
        })


class AdminUserDetailView(ApiView):
    permission_classes = [HasRole]
    required_roles = SUPPORT_ROLES

    @extend_schema(responses=ok(inline_serializer("AdminUserData", {"user": AdminUserSerializer()}), "AdminUserResponse"))
    def get(self, request, user_id):
        user = get_object_or_404(User.objects.prefetch_related("staff_roles"), id=user_id)
        try:
            profile = user.profile
            profile_data = {
                "headline": profile.headline,
                "city": profile.city,
                "country": profile.country,
                "country_code": profile.country_code,
                "is_discoverable": profile.is_discoverable,
                "completion_percent": profile.completion_percent,
                "last_active_at": profile.last_active_at.isoformat(),
            }
        except Exception:
            profile_data = None
        subscription = user.subscriptions.order_by("-created_at").first()
        from apps.wallet.models import Wallet
        wallet = Wallet.objects.filter(user=user).first()
        return api_response({
            "user": AdminUserSerializer(user).data,
            "wallet": {
                "balance": wallet.balance if wallet else 0,
            } if wallet else {"balance": 0},
            "profile": profile_data,
            "verifications": [
                {
                    "id": str(v.id), "type": v.type, "status": v.status,
                    "provider": v.provider, "reviewed_at": v.reviewed_at.isoformat() if v.reviewed_at else None,
                    "created_at": v.created_at.isoformat(),
                }
                for v in user.verifications.order_by("-created_at")[:20]
            ],
            "subscription": (
                {
                    "id": str(subscription.id), "plan": subscription.plan.tier,
                    "status": subscription.status,
                    "current_period_end": subscription.current_period_end.isoformat(),
                }
                if subscription else None
            ),
            "reports_received": [
                {"id": str(r.id), "category": r.category, "status": r.status, "created_at": r.created_at.isoformat()}
                for r in user.reports_received.order_by("-created_at")[:20]
            ],
            "support_cases": [
                {"id": str(c.id), "subject": c.subject, "status": c.status, "created_at": c.created_at.isoformat()}
                for c in user.support_cases.order_by("-created_at")[:20]
            ],
            "moderation_actions": [
                {"id": str(a.id), "action": a.action, "reason": a.reason[:200], "created_at": a.created_at.isoformat()}
                for a in user.moderation_received.order_by("-created_at")[:20]
            ],
            "login_events": [
                {"outcome": e.outcome, "suspicious": e.suspicious, "created_at": e.created_at.isoformat()}
                for e in user.login_events.order_by("-created_at")[:10]
            ],
        })


class AdminWalletAdjustSerializer(serializers.Serializer):
    amount = serializers.IntegerField()
    reason = serializers.CharField(max_length=500)


class AdminWalletAdjustView(ApiView):
    """Credit or debit a member's coin wallet. Finance/admin roles only;
    every adjustment is written to the immutable ledger and audit log."""

    serializer_class = AdminWalletAdjustSerializer
    permission_classes = [HasRole]
    required_roles = ADMIN_ROLES + (StaffRole.FINANCE_OFFICER,)

    def post(self, request, user_id):
        from apps.wallet import services as wallet_services
        from apps.wallet.models import Wallet

        target = get_object_or_404(User, id=user_id)
        serializer = AdminWalletAdjustSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        amount = serializer.validated_data["amount"]
        reason = serializer.validated_data["reason"]
        try:
            tx = wallet_services.adjust(
                user=target, amount=amount, reason=reason, actor=request.user,
            )
        except wallet_services.InsufficientBalance as exc:
            raise ValidationError({"detail": str(exc)})
        except ValueError as exc:
            raise ValidationError({"detail": str(exc)})
        wallet = Wallet.objects.filter(user=target).first()
        _audit(request, "admin.wallet_adjust", "user", target.id, {
            "amount": amount, "reason": reason[:200],
            "balance_after": tx.balance_after,
        })
        return api_response({
            "transaction_id": str(tx.pk),
            "amount": tx.amount,
            "balance_after": tx.balance_after,
            "wallet_balance": wallet.balance if wallet else tx.balance_after,
        })


class AdminUserStatusSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[
        AccountStatus.ACTIVE, AccountStatus.SUSPENDED, AccountStatus.DELETED,
    ])
    reason = serializers.CharField(max_length=500)


class AdminUserStatusView(ApiView):
    serializer_class = AdminUserStatusSerializer
    permission_classes = [HasRole]
    required_roles = ADMIN_ROLES

    @extend_schema(
        request=AdminUserStatusSerializer,
        responses=ok(inline_serializer("AdminUserData", {"user": AdminUserSerializer()}), "AdminUserStatusResponse"),
    )
    def post(self, request, user_id):
        user = get_object_or_404(User, id=user_id)
        serializer = AdminUserStatusSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data["status"]
        previous = user.status
        user.status = new_status
        user.save(update_fields=["status", "updated_at"])
        _audit(request, "admin.user_status", "user", user.id, {
            "previous": previous, "new": new_status,
            "reason": serializer.validated_data["reason"][:200],
        })
        return api_response({"user": AdminUserSerializer(user).data})


class AdminAuditLogSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True)

    class Meta:
        model = AuditLog
        fields = (
            "id", "actor_email", "actor_role", "action", "target_type",
            "target_id", "details", "created_at",
        )
        read_only_fields = fields


class AdminAuditLogView(ApiView):
    permission_classes = [HasRole]
    required_roles = ADMIN_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("AuditLogData", {"entries": AdminAuditLogSerializer(many=True)}),
            "AuditLogResponse",
        )
    )
    def get(self, request):
        qs = AuditLog.objects.select_related("actor").order_by("-created_at")
        action = request.query_params.get("action")
        target_type = request.query_params.get("target_type")
        target_id = request.query_params.get("target_id")
        if action:
            qs = qs.filter(action__icontains=action)
        if target_type:
            qs = qs.filter(target_type=target_type)
        if target_id:
            qs = qs.filter(target_id=target_id)
        return api_response({"entries": AdminAuditLogSerializer(qs[:200], many=True).data})


class SupportCaseSerializer(serializers.ModelSerializer):
    """Staff-facing serializer — includes internal_notes."""

    assigned_to_email = serializers.EmailField(source="assigned_to.email", read_only=True)
    user_email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = SupportCase
        fields = (
            "id", "subject", "body", "status", "assigned_to", "assigned_to_email",
            "user_email", "resolution", "resolved_at", "internal_notes", "created_at",
        )
        read_only_fields = fields


class SupportCasePublicSerializer(serializers.ModelSerializer):
    """User-facing serializer — never exposes internal notes."""

    class Meta:
        model = SupportCase
        fields = ("id", "subject", "body", "status", "resolution", "resolved_at", "created_at")
        read_only_fields = fields


class SupportCaseCreateSerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=200)
    body = serializers.CharField(max_length=5000)


class SupportCaseCreateView(ApiView):
    serializer_class = SupportCaseCreateSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=SupportCaseCreateSerializer,
        responses=created(inline_serializer("SupportCaseData", {"case": SupportCaseSerializer()}), "SupportCaseCreateResponse"),
    )
    def post(self, request):
        serializer = SupportCaseCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        case = SupportCase.objects.create(
            user=request.user,
            subject=serializer.validated_data["subject"],
            body=serializer.validated_data["body"],
        )
        return api_response({"case": SupportCasePublicSerializer(case).data},
                            status=status.HTTP_201_CREATED)


class SupportCaseListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("SupportCaseListData", {"cases": SupportCaseSerializer(many=True)}),
            "SupportCaseListResponse",
        )
    )
    def get(self, request):
        cases = request.user.support_cases.order_by("-created_at")[:50]
        return api_response({"cases": SupportCasePublicSerializer(cases, many=True).data})


class AdminSupportCaseListView(ApiView):
    permission_classes = [HasRole]
    required_roles = SUPPORT_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("AdminSupportCaseListData", {"cases": SupportCaseSerializer(many=True)}),
            "AdminSupportCaseListResponse",
        )
    )
    def get(self, request):
        qs = SupportCase.objects.select_related("user", "assigned_to").order_by("-created_at")
        status_filter = request.query_params.get("status")
        assignee = request.query_params.get("assigned_to")
        if status_filter:
            qs = qs.filter(status=status_filter)
        if assignee == "me":
            qs = qs.filter(assigned_to=request.user)
        elif assignee == "unassigned":
            qs = qs.filter(assigned_to__isnull=True)
        elif assignee:
            qs = qs.filter(assigned_to_id=assignee)
        return api_response({
            "cases": SupportCaseSerializer(qs[:100], many=True).data,
        })


class AdminSupportCaseUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=SupportCaseStatus.choices, required=False)
    resolution = serializers.CharField(max_length=5000, required=False, allow_blank=True, default="")
    assigned_to = serializers.UUIDField(required=False, allow_null=True)
    note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class AdminSupportCaseUpdateView(ApiView):
    serializer_class = AdminSupportCaseUpdateSerializer
    permission_classes = [HasRole]
    required_roles = SUPPORT_ROLES

    @extend_schema(
        request=AdminSupportCaseUpdateSerializer,
        responses=ok(inline_serializer("SupportCaseData", {"case": SupportCaseSerializer()}), "AdminSupportCaseUpdateResponse"),
    )
    def post(self, request, case_id):
        case = get_object_or_404(SupportCase, id=case_id)
        serializer = AdminSupportCaseUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        if "status" in data:
            case.status = data["status"]
            if data["status"] in (SupportCaseStatus.RESOLVED, SupportCaseStatus.CLOSED):
                case.resolved_at = timezone.now()
            elif case.resolved_at and data["status"] in (SupportCaseStatus.OPEN, SupportCaseStatus.IN_PROGRESS):
                case.resolved_at = None
        if "resolution" in data:
            case.resolution = data["resolution"]
        if "assigned_to" in data:
            assignee = None
            if data["assigned_to"] is not None:
                assignee = get_object_or_404(User, id=data["assigned_to"])
                if not assignee.is_staff_user:
                    return api_response(
                        {"error": {"code": "invalid", "message": "Assignee must be a staff member."}},
                        status=status.HTTP_400_BAD_REQUEST,
                    )
            case.assigned_to = assignee
        if data.get("note"):
            case.internal_notes = list(case.internal_notes or []) + [{
                "author": request.user.email,
                "body": data["note"],
                "created_at": timezone.now().isoformat(),
            }]
        case.save()
        _audit(request, "admin.support_case", "support_case", case.id, {
            "status": case.status, "assigned_to": str(case.assigned_to_id or ""),
        })
        return api_response({"case": SupportCaseSerializer(case).data})
