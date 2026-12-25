from django.urls import path

from apps.verification.views import (
    StaffVerificationQueueView,
    StaffVerificationReviewView,
    VerificationCreateView,
    VerificationListView,
    VerificationSyncView,
    VerificationWebhookView,
)

urlpatterns = [
    path("", VerificationCreateView.as_view(), name="verification-create"),
    path("list/", VerificationListView.as_view(), name="verification-list"),
    path("<uuid:verification_id>/sync/", VerificationSyncView.as_view(), name="verification-sync"),
    path("webhook/", VerificationWebhookView.as_view(), name="verification-webhook"),
    path("staff/queue/", StaffVerificationQueueView.as_view(), name="verification-staff-queue"),
    path("staff/<uuid:verification_id>/review/", StaffVerificationReviewView.as_view(), name="verification-staff-review"),
]
