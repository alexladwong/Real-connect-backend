from django.urls import path

from apps.messaging.views import MessageDetailView, ReactionView

urlpatterns = [
    path("<uuid:message_id>/", MessageDetailView.as_view(), name="message-detail"),
    path("<uuid:message_id>/reactions/", ReactionView.as_view(), name="message-reaction"),
]
