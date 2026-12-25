from django.urls import path

from apps.discovery.views import DiscoveryFeedView

urlpatterns = [
    path("feed/", DiscoveryFeedView.as_view(), name="discovery-feed"),
]
