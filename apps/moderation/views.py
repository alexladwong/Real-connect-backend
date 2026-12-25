"""Moderation API (staff-facing): report queue, actions, appeals."""
import logging

from django.db import transaction
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers, status
from rest_framework.response import Response

from apps.accounts.models import AccountStatus, User
from apps.audit.models import AuditLog, StaffRole
from apps.common.pagination import api_response
from apps.common.permissions import HasRole, IsActiveAccount
from apps.moderation.models import (
    AppealStatus,
    ModerationAction,
    ModerationActionType,
    ModerationAppeal,
)
from apps.safety.models import Report, ReportStatus
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.common.schema import created, ok

logger = logging.getLogger(__name__)

MODERATOR_ROLES = (StaffRole.MODERATOR, StaffRole.ADMIN, StaffRole.SUPER_ADMIN)


def _audit(request, action, target_type, target_id, details=None):
    AuditLog.objects.create(
        actor=request.user,
        actor_role=(request.user.staff_roles.filter(is_active=True).values_list("role", flat=True).first() or ""),
        action=action,
        target_type=target_type,
        target_id=str(target_id),
        details=details or {},
        ip_hash="",
        request_id=getattr(request, "request_id", ""),
    )


class ReportSerializer(serializers.ModelSerializer):
    reporter_email = serializers.EmailField(source="reporter.email", read_only=True)
    reported_user_email = serializers.EmailField(source="reported_user.email", read_only=True)

    class Meta:
        model = Report
        fields = (
            "id", "reporter_email", "target_type", "target_id", "reported_user",
            "reported_user_email", "category", "details", "status",
            "resolution_note", "resolved_by", "resolved_at", "created_at",
        )
        read_only_fields = fields


class ReportQueueView(ApiView):
    permission_classes = [HasRole]
    required_roles = MODERATOR_ROLES + (StaffRole.SUPPORT_AGENT,)

    @extend_schema(
        responses=ok(
            inline_serializer("ReportQueueData", {"reports": ReportSerializer(many=True)}),
            "ReportQueueResponse",
        )
    )
    def get(self, request):
        qs = Report.objects.select_related("reporter", "reported_user").order_by("created_at")
        status_filter = request.query_params.get("status")
        if status_filter:
            qs = qs.filter(status=status_filter)
        else:
            qs = qs.filter(status__in=[ReportStatus.OPEN, ReportStatus.IN_REVIEW])
        reports = qs[:100]
        return api_response({"reports": ReportSerializer(reports, many=True).data})


class ReportDetailView(ApiView):
    permission_classes = [HasRole]
    required_roles = MODERATOR_ROLES + (StaffRole.SUPPORT_AGENT,)

    @extend_schema(responses=ok(inline_serializer("ReportData", {"report": ReportSerializer()}), "ReportResponse"))
    def get(self, request, report_id):
        report = get_object_or_404(Report.objects.select_related("reporter", "reported_user"), id=report_id)
        return api_response({"report": ReportSerializer(report).data})


class ReportResolveSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[ReportStatus.RESOLVED, ReportStatus.DISMISSED, ReportStatus.IN_REVIEW])
    resolution_note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class ReportResolveView(ApiView):
    serializer_class = ReportResolveSerializer
    permission_classes = [HasRole]
    required_roles = MODERATOR_ROLES

    @extend_schema(
        request=ReportResolveSerializer,
        responses=ok(inline_serializer("ReportData", {"report": ReportSerializer()}), "ReportResolveResponse"),
    )
    def post(self, request, report_id):
        report = get_object_or_404(Report, id=report_id)
        serializer = ReportResolveSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        report.status = data["status"]
        report.resolution_note = data.get("resolution_note", "")
        report.resolved_by = request.user
        report.resolved_at = timezone.now()
        report.save()
        _audit(request, "report.resolve", "report", report.id,
               {"status": report.status, "note": report.resolution_note[:200]})
        return api_response({"report": ReportSerializer(report).data})


class ModerationActionSerializer(serializers.ModelSerializer):
    actor_email = serializers.EmailField(source="actor.email", read_only=True)
    target_email = serializers.EmailField(source="target_user.email", read_only=True)

    class Meta:
        model = ModerationAction
        fields = (
            "id", "actor_email", "target_user", "target_email", "report",
            "action", "reason", "evidence_reference", "previous_status",
            "resulting_status", "created_at",
        )
        read_only_fields = fields


class ModerationActionCreateSerializer(serializers.Serializer):
    target_user_id = serializers.UUIDField()
    report_id = serializers.UUIDField(required=False, allow_null=True)
    action = serializers.ChoiceField(choices=ModerationActionType.choices)
    reason = serializers.CharField(max_length=2000)
    evidence_reference = serializers.CharField(max_length=255, required=False, allow_blank=True, default="")


class ModerationActionCreateView(ApiView):
    serializer_class = ModerationActionCreateSerializer
    """Apply a moderation action to a user account. Fully audited."""

    permission_classes = [HasRole]
    required_roles = MODERATOR_ROLES

    @extend_schema(
        request=ModerationActionCreateSerializer,
        responses=created(
            inline_serializer("ModerationActionData", {"action": ModerationActionSerializer()}),
            "ModerationActionResponse",
        ),
    )
    def post(self, request):
        serializer = ModerationActionCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        target = get_object_or_404(User, id=data["target_user_id"])
        report = None
        if data.get("report_id"):
            report = Report.objects.filter(id=data["report_id"]).first()

        action = data["action"]
        previous_status = target.status
        resulting_status = previous_status

        status_map = {
            ModerationActionType.SUSPEND: AccountStatus.SUSPENDED,
            ModerationActionType.RESTRICT: AccountStatus.RESTRICTED,
            ModerationActionType.UNSUSPEND: AccountStatus.ACTIVE,
            ModerationActionType.BAN: AccountStatus.DEACTIVATED,
        }
        if action in status_map:
            resulting_status = status_map[action]

        with transaction.atomic():
            if resulting_status != previous_status:
                target.status = resulting_status
                target.save(update_fields=["status"])
                # Revoke sessions for suspended/banned accounts
                if resulting_status in (AccountStatus.SUSPENDED, AccountStatus.DEACTIVATED):
                    from django.utils import timezone as tz
                    target.sessions.filter(is_active=True).update(
                        is_active=False, revoked_at=tz.now()
                    )

            mod_action = ModerationAction.objects.create(
                actor=request.user,
                target_user=target,
                report=report,
                action=action,
                reason=data["reason"],
                evidence_reference=data.get("evidence_reference", ""),
                previous_status=previous_status,
                resulting_status=resulting_status,
            )
            if report and report.status in (ReportStatus.OPEN, ReportStatus.IN_REVIEW):
                report.status = ReportStatus.RESOLVED
                report.resolved_by = request.user
                report.resolved_at = timezone.now()
                report.resolution_note = data["reason"][:500]
                report.save()

        _audit(request, "moderation.action", "user", target.id,
               {"action": action, "previous": previous_status, "resulting": resulting_status})
        return api_response(
            {"action": ModerationActionSerializer(mod_action).data},
            status=status.HTTP_201_CREATED,
        )


class ModerationActionListView(ApiView):
    permission_classes = [HasRole]
    required_roles = MODERATOR_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("ModerationActionListData", {"actions": ModerationActionSerializer(many=True)}),
            "ModerationActionListResponse",
        )
    )
    def get(self, request):
        qs = ModerationAction.objects.select_related("actor", "target_user").order_by("-created_at")
        target = request.query_params.get("target_user")
        if target:
            qs = qs.filter(target_user_id=target)
        return api_response({"actions": ModerationActionSerializer(qs[:100], many=True).data})


class AppealSerializer(serializers.ModelSerializer):
    user_email = serializers.EmailField(source="user.email", read_only=True)

    class Meta:
        model = ModerationAppeal
        fields = ("id", "user", "user_email", "moderation_action", "statement", "status", "review_note", "reviewed_at", "created_at")
        read_only_fields = fields


class AppealCreateSerializer(serializers.Serializer):
    moderation_action_id = serializers.UUIDField()
    statement = serializers.CharField(max_length=2000)


class AppealCreateView(ApiView):
    serializer_class = AppealCreateSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=AppealCreateSerializer,
        responses=created(inline_serializer("AppealData", {"appeal": AppealSerializer()}), "AppealCreateResponse"),
    )
    def post(self, request):
        serializer = AppealCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        action = get_object_or_404(ModerationAction, id=serializer.validated_data["moderation_action_id"])
        if action.target_user_id != request.user.id:
            return Response(
                {"error": {"code": "forbidden", "message": "You can only appeal actions against your own account."}},
                status=status.HTTP_403_FORBIDDEN,
            )
        if ModerationAppeal.objects.filter(moderation_action=action, user=request.user, status=AppealStatus.PENDING).exists():
            return Response(
                {"error": {"code": "duplicate", "message": "An appeal is already pending."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        appeal = ModerationAppeal.objects.create(
            user=request.user,
            moderation_action=action,
            statement=serializer.validated_data["statement"],
        )
        return api_response({"appeal": AppealSerializer(appeal).data}, status=status.HTTP_201_CREATED)


class AppealQueueView(ApiView):
    permission_classes = [HasRole]
    required_roles = MODERATOR_ROLES

    @extend_schema(
        responses=ok(
            inline_serializer("AppealQueueData", {"appeals": AppealSerializer(many=True)}),
            "AppealQueueResponse",
        )
    )
    def get(self, request):
        appeals = ModerationAppeal.objects.select_related("user", "moderation_action").filter(
            status=AppealStatus.PENDING
        ).order_by("created_at")[:100]
        return api_response({"appeals": AppealSerializer(appeals, many=True).data})


class AppealReviewSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=[AppealStatus.ACCEPTED, AppealStatus.REJECTED])
    review_note = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class AppealReviewView(ApiView):
    serializer_class = AppealReviewSerializer
    permission_classes = [HasRole]
    required_roles = MODERATOR_ROLES

    @extend_schema(
        request=AppealReviewSerializer,
        responses=ok(inline_serializer("AppealData", {"appeal": AppealSerializer()}), "AppealReviewResponse"),
    )
    def post(self, request, appeal_id):
        appeal = get_object_or_404(ModerationAppeal, id=appeal_id)
        serializer = AppealReviewSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        with transaction.atomic():
            appeal.status = data["status"]
            appeal.review_note = data.get("review_note", "")
            appeal.reviewed_by = request.user
            appeal.reviewed_at = timezone.now()
            appeal.save()

            # Accepted appeal reinstates the account the action targeted
            if data["status"] == AppealStatus.ACCEPTED and appeal.moderation_action.target_user:
                target = appeal.moderation_action.target_user
                if target.status in (AccountStatus.SUSPENDED, AccountStatus.RESTRICTED):
                    target.status = AccountStatus.ACTIVE
                    target.save(update_fields=["status"])

        _audit(request, "moderation.appeal_review", "appeal", appeal.id,
               {"status": appeal.status})
        return api_response({"appeal": AppealSerializer(appeal).data})
