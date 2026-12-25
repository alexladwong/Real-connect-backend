from django.urls import path

from apps.calls.views import (
    CallAnswerView,
    CallCreateView,
    CallDetailView,
    CallEndView,
    CallListView,
    CallRejectView,
    EntitlementView,
    IceConfigView,
)

urlpatterns = [
    path("config/", IceConfigView.as_view(), name="call-config"),
    path("entitlement/", EntitlementView.as_view(), name="call-entitlement"),
    path("", CallListView.as_view(), name="call-list"),
    path("start/", CallCreateView.as_view(), name="call-start"),
    path("<uuid:call_id>/", CallDetailView.as_view(), name="call-detail"),
    path("<uuid:call_id>/answer/", CallAnswerView.as_view(), name="call-answer"),
    path("<uuid:call_id>/reject/", CallRejectView.as_view(), name="call-reject"),
    path("<uuid:call_id>/end/", CallEndView.as_view(), name="call-end"),
]
