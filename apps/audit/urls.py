from django.urls import path

from apps.audit import ai_admin
from apps.audit.ops import (
    AdminAnalyticsView,
    AdminDashboardView,
    AdminPlanListView,
    AdminStaffAccessView,
    AdminStaffListView,
    AdminStaffRoleView,
    AdminSubscriptionListView,
    AdminSystemHealthView,
)
from apps.audit.views import (
    AdminAuditLogView,
    AdminSupportCaseListView,
    AdminSupportCaseUpdateView,
    AdminUserDetailView,
    AdminUserListView,
    AdminUserStatusView,
    AdminWalletAdjustView,
    SupportCaseCreateView,
    SupportCaseListView,
)

urlpatterns = [
    # Dashboard / analytics / system
    path("dashboard/", AdminDashboardView.as_view(), name="admin-dashboard"),
    path("analytics/", AdminAnalyticsView.as_view(), name="admin-analytics"),
    path("system/health/", AdminSystemHealthView.as_view(), name="admin-system-health"),
    # Staff & roles
    path("staff/", AdminStaffListView.as_view(), name="admin-staff-list"),
    path("staff/<uuid:user_id>/roles/", AdminStaffRoleView.as_view(), name="admin-staff-roles"),
    path("staff/<uuid:user_id>/access/", AdminStaffAccessView.as_view(), name="admin-staff-access"),
    # Finance
    path("subscriptions/", AdminSubscriptionListView.as_view(), name="admin-subscriptions"),
    path("plans/", AdminPlanListView.as_view(), name="admin-plans"),
    # User-facing support cases
    path("support-cases/", SupportCaseCreateView.as_view(), name="support-case-create"),
    path("support-cases/list/", SupportCaseListView.as_view(), name="support-case-list"),
    # Staff endpoints
    path("users/", AdminUserListView.as_view(), name="admin-user-list"),
    path("users/<uuid:user_id>/", AdminUserDetailView.as_view(), name="admin-user-detail"),
    path("users/<uuid:user_id>/status/", AdminUserStatusView.as_view(), name="admin-user-status"),
    path("users/<uuid:user_id>/wallet-adjust/", AdminWalletAdjustView.as_view(), name="admin-wallet-adjust"),
    path("audit/", AdminAuditLogView.as_view(), name="admin-audit-log"),
    path("support-cases/admin/", AdminSupportCaseListView.as_view(), name="admin-support-case-list"),
    path("support-cases/admin/<uuid:case_id>/", AdminSupportCaseUpdateView.as_view(), name="admin-support-case-update"),
    # AI administration (aggregate metrics only — no private conversation content)
    path("ai/stats/", ai_admin.AdminAIStatsView.as_view(), name="admin-ai-stats"),
    path("ai/health/", ai_admin.AdminAIHealthView.as_view(), name="admin-ai-health"),
    path("ai/config/", ai_admin.AdminAIConfigView.as_view(), name="admin-ai-config"),
    path("ai/config/update/", ai_admin.AdminAIConfigUpdateView.as_view(), name="admin-ai-config-update"),
]
