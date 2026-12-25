from django.urls import path

from apps.matchmaking.views import PassView

urlpatterns = [
    path("", PassView.as_view(), name="pass-create"),
]
