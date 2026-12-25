from django.urls import path

from apps.matchmaking.views import (
    MatchDetailView,
    MatchFeedbackView,
    MatchListView,
    UnmatchView,
)

urlpatterns = [
    path("", MatchListView.as_view(), name="match-list"),
    path("<uuid:match_id>/", MatchDetailView.as_view(), name="match-detail"),
    path("<uuid:match_id>/unmatch/", UnmatchView.as_view(), name="match-unmatch"),
    path("<uuid:match_id>/feedback/", MatchFeedbackView.as_view(), name="match-feedback"),
]
