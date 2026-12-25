from django.urls import path

from apps.safety.views import (
    BlockDetailView,
    BlockListCreateView,
    MyReportsView,
    ReportCreateView,
)

urlpatterns = [
    path("blocks/", BlockListCreateView.as_view(), name="block-list"),
    path("blocks/<uuid:user_id>/", BlockDetailView.as_view(), name="block-detail"),
    path("reports/", ReportCreateView.as_view(), name="report-create"),
    path("reports/mine/", MyReportsView.as_view(), name="report-mine"),
]
