"""Notification API views."""
from rest_framework import serializers, status
from rest_framework.response import Response
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.common.schema import created, ok

from apps.common.pagination import CursorPagination, api_response
from apps.common.permissions import IsActiveAccount
from apps.notifications import services
from apps.notifications.models import Notification, NotificationPreference, PushDevice
from apps.common.api_view import ApiView


class NotificationSerializer(serializers.ModelSerializer):
    class Meta:
        model = Notification
        fields = ("id", "type", "title", "body", "data", "status", "read_at", "created_at")
        read_only_fields = fields


class NotificationListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer(
                "NotificationListData",
                {
                    "next": serializers.CharField(required=False, allow_null=True),
                    "previous": serializers.CharField(required=False, allow_null=True),
                    "results": NotificationSerializer(many=True),
                },
            ),
            "NotificationListResponse",
        )
    )
    def get(self, request):
        qs = request.user.notifications.order_by("-created_at")
        unread_only = request.query_params.get("unread") == "true"
        if unread_only:
            qs = qs.filter(read_at__isnull=True)
        paginator = CursorPagination()
        page = paginator.paginate_queryset(qs, request, view=self)
        return paginator.get_paginated_response(NotificationSerializer(page, many=True).data)


class NotificationReadView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="NotificationReadResponse"))
    def post(self, request, notification_id):
        from django.utils import timezone
        updated = request.user.notifications.filter(id=notification_id, read_at__isnull=True).update(
            read_at=timezone.now()
        )
        if not updated:
            exists = request.user.notifications.filter(id=notification_id).exists()
            if not exists:
                return Response(
                    {"error": {"code": "not_found", "message": "Notification not found."}},
                    status=status.HTTP_404_NOT_FOUND,
                )
        return api_response(message="Marked as read.")


class NotificationMarkAllReadView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(
        responses=ok(
            inline_serializer("NotificationMarkAllData", {"marked": serializers.IntegerField()}),
            "NotificationMarkAllResponse",
        )
    )
    def post(self, request):
        from django.utils import timezone
        count = request.user.notifications.filter(read_at__isnull=True).update(read_at=timezone.now())
        return api_response({"marked": count})


class NotificationPreferenceSerializer(serializers.ModelSerializer):
    class Meta:
        model = NotificationPreference
        fields = ("email_enabled", "push_enabled", "in_app_enabled", "muted_types")


class NotificationPreferencesView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("NotificationPrefsData", {"preferences": NotificationPreferenceSerializer()}), "NotificationPrefsResponse"))
    def get(self, request):
        pref = services.get_or_create_preferences(request.user)
        return api_response({"preferences": NotificationPreferenceSerializer(pref).data})

    @extend_schema(
        request=NotificationPreferenceSerializer,
        responses=ok(inline_serializer("NotificationPrefsData", {"preferences": NotificationPreferenceSerializer()}), "NotificationPrefsPatchResponse"),
    )
    def patch(self, request):
        pref = services.get_or_create_preferences(request.user)
        serializer = NotificationPreferenceSerializer(pref, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return api_response({"preferences": NotificationPreferenceSerializer(pref).data})


class PushDeviceSerializer(serializers.ModelSerializer):
    class Meta:
        model = PushDevice
        fields = ("id", "token", "platform", "is_active", "last_seen_at")
        read_only_fields = ("id", "is_active", "last_seen_at")

    def validate_platform(self, value):
        if value not in ("android", "ios", "web"):
            raise serializers.ValidationError("Platform must be android or ios.")
        return value


class PushDeviceView(ApiView):
    serializer_class = PushDeviceSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=PushDeviceSerializer,
        responses=created(inline_serializer("PushDeviceData", {"device": PushDeviceSerializer()}), "PushDeviceResponse"),
    )
    def post(self, request):
        serializer = PushDeviceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        device, _ = PushDevice.objects.update_or_create(
            user=request.user,
            token=serializer.validated_data["token"],
            defaults={
                "platform": serializer.validated_data["platform"],
                "is_active": True,
            },
        )
        return api_response({"device": PushDeviceSerializer(device).data}, status=status.HTTP_201_CREATED)

    @extend_schema(responses=ok(name="PushDeviceDeleteResponse"))
    def delete(self, request, device_id):
        deleted, _ = request.user.push_devices.filter(id=device_id).delete()
        if not deleted:
            return Response(
                {"error": {"code": "not_found", "message": "Device not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return api_response(message="Device removed.")
