from django.urls import path

from apps.location import views

urlpatterns = [
    path("resolve/", views.ResolveLocationView.as_view(), name="location-resolve"),
    path("current/", views.CurrentLocationView.as_view(), name="location-current"),
    path("refresh/", views.RefreshLocationView.as_view(), name="location-refresh"),
    path("manual/", views.ManualLocationView.as_view(), name="location-manual"),
    path("preferences/", views.LocationPreferenceView.as_view(), name="location-preferences"),
    path("discovery-anchor/", views.DiscoveryAnchorView.as_view(), name="location-discovery-anchor"),
    path("travel-mode/", views.TravelModeView.as_view(), name="location-travel-mode"),
    path("consent/", views.LocationConsentView.as_view(), name="location-consent"),
]
