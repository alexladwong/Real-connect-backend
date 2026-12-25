from django.urls import path

from apps.moderation.views import (
    AppealCreateView,
    AppealQueueView,
    AppealReviewView,
    ModerationActionCreateView,
    ModerationActionListView,
    ReportDetailView,
    ReportQueueView,
    ReportResolveView,
)

urlpatterns = [
    path("reports/", ReportQueueView.as_view(), name="moderation-report-queue"),
    path("reports/<uuid:report_id>/", ReportDetailView.as_view(), name="moderation-report-detail"),
    path("reports/<uuid:report_id>/resolve/", ReportResolveView.as_view(), name="moderation-report-resolve"),
    path("actions/", ModerationActionCreateView.as_view(), name="moderation-action-create"),
    path("actions/list/", ModerationActionListView.as_view(), name="moderation-action-list"),
    path("appeals/", AppealCreateView.as_view(), name="moderation-appeal-create"),
    path("appeals/queue/", AppealQueueView.as_view(), name="moderation-appeal-queue"),
    path("appeals/<uuid:appeal_id>/review/", AppealReviewView.as_view(), name="moderation-appeal-review"),
]
