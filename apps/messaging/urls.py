from django.urls import path

from apps.messaging.views import (
    ConversationCreateView,
    ConversationDetailView,
    ConversationListView,
    MarkReadView,
    MessageCreateView,
    MessageListView,
)

urlpatterns = [
    path("", ConversationListView.as_view(), name="conversation-list"),
    path("create/", ConversationCreateView.as_view(), name="conversation-create"),
    path("<uuid:conversation_id>/", ConversationDetailView.as_view(), name="conversation-detail"),
    path("<uuid:conversation_id>/messages/", MessageListView.as_view(), name="message-list"),
    path("<uuid:conversation_id>/messages/send/", MessageCreateView.as_view(), name="message-create"),
    path("<uuid:conversation_id>/read/", MarkReadView.as_view(), name="conversation-read"),
]
