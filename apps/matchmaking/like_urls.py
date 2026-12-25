from django.urls import path

from apps.matchmaking.views import LikeView

urlpatterns = [
    path("", LikeView.as_view(), name="like-create"),
]
