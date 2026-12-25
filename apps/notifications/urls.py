from django.urls import path

from apps.notifications.views import (
    NotificationListView,
    NotificationMarkAllReadView,
    NotificationPreferencesView,
    NotificationReadView,
    PushDeviceView,
)

urlpatterns = [
    path("", NotificationListView.as_view(), name="notification-list"),
    path("read-all/", NotificationMarkAllReadView.as_view(), name="notification-read-all"),
    path("preferences/", NotificationPreferencesView.as_view(), name="notification-preferences"),
    path("devices/", PushDeviceView.as_view(), name="push-device"),
    path("devices/<uuid:device_id>/", PushDeviceView.as_view(), name="push-device-delete"),
    path("<uuid:notification_id>/read/", NotificationReadView.as_view(), name="notification-read"),
]
