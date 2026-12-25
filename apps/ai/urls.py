from django.urls import path

from apps.ai import views

urlpatterns = [
    path("status/", views.AIStatusView.as_view(), name="ai-status"),
    path("bio-suggestions/", views.BioSuggestionsView.as_view(), name="ai-bio-suggestions"),
    path("assistant/", views.AssistantMessageView.as_view(), name="ai-assistant"),
    path("conversations/", views.AIConversationListView.as_view(), name="ai-conversations"),
    path(
        "conversations/<uuid:conversation_id>/",
        views.AIConversationDetailView.as_view(),
        name="ai-conversation-detail",
    ),
    path(
        "conversations/<uuid:conversation_id>/delete/",
        views.AIConversationDeleteView.as_view(),
        name="ai-conversation-delete",
    ),
    path("match-discovery/", views.MatchDiscoveryView.as_view(), name="ai-match-discovery"),
    path(
        "compatibility/<uuid:user_id>/",
        views.CompatibilityView.as_view(),
        name="ai-compatibility",
    ),
    path("preferences/", views.AIPreferencesView.as_view(), name="ai-preferences"),
    path("recommendations/", views.AIRecommendationsView.as_view(), name="ai-recommendations"),
    path(
        "recommendations/feedback/",
        views.AIRecommendationFeedbackView.as_view(),
        name="ai-recommendation-feedback",
    ),
    # Conversation intelligence
    path(
        "conversation-coach/starters/",
        views.ConversationStartersView.as_view(),
        name="ai-conversation-starters",
    ),
    path(
        "conversation-coach/suggest/",
        views.MessageSuggestionsView.as_view(),
        name="ai-message-suggestions",
    ),
    path(
        "conversation-coach/coach/",
        views.ConversationCoachView.as_view(),
        name="ai-conversation-coach",
    ),
    path(
        "conversation-coach/translate/",
        views.TranslateMessageView.as_view(),
        name="ai-translate",
    ),
    # Relationship companion
    path("companion/", views.CompanionView.as_view(), name="ai-companion"),
    # Date planning
    path("dates/suggest/", views.DateSuggestView.as_view(), name="ai-date-suggest"),
    path("dates/venues/", views.DateVenueSearchView.as_view(), name="ai-date-venues"),
    path("dates/", views.DatePlanListCreateView.as_view(), name="ai-date-plans"),
    path(
        "dates/<uuid:plan_id>/respond/",
        views.DatePlanRespondView.as_view(),
        name="ai-date-respond",
    ),
    path(
        "dates/<uuid:plan_id>/confirm/",
        views.DatePlanConfirmView.as_view(),
        name="ai-date-confirm",
    ),
    path(
        "dates/<uuid:plan_id>/cancel/",
        views.DatePlanCancelView.as_view(),
        name="ai-date-cancel",
    ),
    path(
        "dates/<uuid:plan_id>/feedback/",
        views.DatePlanFeedbackView.as_view(),
        name="ai-date-feedback",
    ),
]
