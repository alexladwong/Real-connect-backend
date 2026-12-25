"""Safety API: blocks and reports (user-facing)."""
from rest_framework import serializers, status
from rest_framework.response import Response

from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.safety.models import Block, Report, ReportCategory, ReportTargetType
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.common.schema import created, ok


class BlockSerializer(serializers.ModelSerializer):
    class Meta:
        model = Block
        fields = ("id", "blocked", "reason", "created_at")
        read_only_fields = fields


class BlockCreateSerializer(serializers.Serializer):
    user_id = serializers.UUIDField()
    reason = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")


class BlockedUserSerializer(serializers.Serializer):
    user_id = serializers.UUIDField(source="blocked_id")
    reason = serializers.CharField()
    created_at = serializers.DateTimeField()


class BlockListCreateView(ApiView):
    serializer_class = BlockCreateSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer(
                "BlockListData",
                {
                    "blocked": BlockedUserSerializer(many=True),
                },
            ),
            "BlockListResponse",
        )
    )
    def get(self, request):
        blocks = request.user.blocks_made.select_related("blocked").order_by("-created_at")
        return api_response({
            "blocked": [
                {"user_id": str(b.blocked_id), "reason": b.reason, "created_at": b.created_at}
                for b in blocks
            ]
        })

    @extend_schema(
        request=BlockCreateSerializer,
        responses=created(
            inline_serializer("BlockData", {"blocked_user_id": serializers.UUIDField()}),
            "BlockCreateResponse",
        ),
    )
    def post(self, request):
        serializer = BlockCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        from apps.accounts.models import User
        try:
            target = User.objects.get(id=serializer.validated_data["user_id"])
        except User.DoesNotExist:
            return Response(
                {"error": {"code": "not_found", "message": "User not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        if target.id == request.user.id:
            return Response(
                {"error": {"code": "invalid", "message": "Cannot block yourself."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        block, _ = Block.objects.get_or_create(
            blocker=request.user, blocked=target,
            defaults={"reason": serializer.validated_data.get("reason", "")},
        )
        return api_response({"blocked_user_id": str(target.id)}, status=status.HTTP_201_CREATED)


class BlockDetailView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="BlockDeleteResponse"))
    def delete(self, request, user_id):
        deleted, _ = request.user.blocks_made.filter(blocked_id=user_id).delete()
        if not deleted:
            return Response(
                {"error": {"code": "not_found", "message": "Block not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return api_response(message="User unblocked.")


class ReportSerializer(serializers.ModelSerializer):
    class Meta:
        model = Report
        fields = ("id", "target_type", "target_id", "reported_user", "category", "details", "status", "created_at")
        read_only_fields = fields


class ReportCreateSerializer(serializers.Serializer):
    target_type = serializers.ChoiceField(choices=ReportTargetType.choices)
    target_id = serializers.UUIDField()
    reported_user_id = serializers.UUIDField(required=False, allow_null=True)
    category = serializers.ChoiceField(choices=ReportCategory.choices)
    details = serializers.CharField(max_length=2000, required=False, allow_blank=True, default="")


class ReportCreateView(ApiView):
    serializer_class = ReportCreateSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=ReportCreateSerializer,
        responses=created(inline_serializer("ReportData", {"report": ReportSerializer()}), "ReportCreateResponse"),
    )
    def post(self, request):
        serializer = ReportCreateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        reported_user = None
        if data.get("reported_user_id"):
            from apps.accounts.models import User
            reported_user = User.objects.filter(id=data["reported_user_id"]).first()

        report = Report.objects.create(
            reporter=request.user,
            target_type=data["target_type"],
            target_id=data["target_id"],
            reported_user=reported_user,
            category=data["category"],
            details=data.get("details", ""),
        )
        return api_response({"report": ReportSerializer(report).data}, status=status.HTTP_201_CREATED)


class MyReportsView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("MyReportsData", {"reports": ReportSerializer(many=True)}),
            "MyReportsResponse",
        )
    )
    def get(self, request):
        reports = request.user.reports_made.order_by("-created_at")[:50]
        return api_response({"reports": ReportSerializer(reports, many=True).data})
