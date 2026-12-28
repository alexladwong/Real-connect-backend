"""Call REST API — lifecycle + WebRTC config."""
from apps.calls import services
from apps.calls.models import CallSession
from apps.calls.serializers import CallSessionSerializer, CallStartSerializer
from apps.common.api_view import ApiView
from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import serializers
from rest_framework.exceptions import ValidationError


def _get_participant_call(request, call_id) -> CallSession:
    call = CallSession.objects.filter(pk=call_id).first()
    if call is None or request.user.pk not in (call.caller_id, call.callee_id):
        raise ValidationError({"call": "Call not found."})
    return call


class IceConfigView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=inline_serializer("IceConfig", {"ice_servers": serializers.ListField()}))
    def get(self, request):
        return api_response({"ice_servers": services.ice_servers()})


class EntitlementView(ApiView):
    permission_classes = [IsActiveAccount]

    def get(self, request):
        from apps.subscriptions.services import user_tier
        from apps.wallet.models import ActionCost
        from apps.wallet.services import balance_for

        audio_cost = ActionCost.objects.filter(key="audio_call_minute", is_active=True).values_list(
            "cost_points", flat=True
        ).first()
        if audio_cost is None:
            audio_cost = 10
        return api_response({
            "can_call": services.has_call_entitlement(request.user, "audio"),
            "can_video": services.has_call_entitlement(request.user, "video"),
            "is_premium": user_tier(request.user) in {"premium", "elite"},
            "ice_servers": services.ice_servers(),
            "call_min_coins": services.call_min_coins(),
            "audio_points_per_minute": audio_cost,
            "wallet_balance": balance_for(request.user),
        })


class CallListView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=CallSessionSerializer(many=True))
    def get(self, request):
        qs = services.call_history(request.user)
        return api_response({
            "results": CallSessionSerializer(qs, many=True, context={"request": request}).data,
        })


class CallCreateView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(request=CallStartSerializer)
    def post(self, request):
        serializer = CallStartSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        payload = serializer.validated_data
        call = services.start_call(
            request.user,
            str(payload["callee_id"]),
            call_type=payload["call_type"],
        )
        return api_response(
            {"call": CallSessionSerializer(call, context={"request": request}).data,
             "ice_servers": services.ice_servers()},
            status=201,
        )


class CallDetailView(ApiView):
    permission_classes = [IsActiveAccount]

    def get(self, request, call_id):
        call = _get_participant_call(request, call_id)
        return api_response({"call": CallSessionSerializer(call, context={"request": request}).data})


class CallAnswerView(ApiView):
    permission_classes = [IsActiveAccount]

    def post(self, request, call_id):
        call = _get_participant_call(request, call_id)
        call = services.answer_call(request.user, call)
        return api_response({"call": CallSessionSerializer(call, context={"request": request}).data})


class CallRejectView(ApiView):
    permission_classes = [IsActiveAccount]

    def post(self, request, call_id):
        call = _get_participant_call(request, call_id)
        call = services.reject_call(request.user, call)
        return api_response({"call": CallSessionSerializer(call, context={"request": request}).data})


class CallEndView(ApiView):
    permission_classes = [IsActiveAccount]

    def post(self, request, call_id):
        call = _get_participant_call(request, call_id)
        reason = str(request.data.get("reason", "hangup"))[:40]
        call = services.end_call(request.user, call, reason=reason)
        return api_response({"call": CallSessionSerializer(call, context={"request": request}).data})
