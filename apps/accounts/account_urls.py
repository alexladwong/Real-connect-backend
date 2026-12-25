"""Account self-service routes (sessions)."""
from django.urls import path

from apps.accounts import views

urlpatterns = [
    path("sessions/", views.SessionListView.as_view(), name="account-sessions"),
    path("sessions/revoke-all/", views.SessionRevokeAllView.as_view(), name="account-sessions-revoke-all"),
    path("sessions/<uuid:session_id>/", views.SessionRevokeView.as_view(), name="account-session-revoke"),
]
