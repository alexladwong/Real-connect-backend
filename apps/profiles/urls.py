from django.urls import path

from apps.profiles import views

urlpatterns = [
    path("profile/", views.ProfileView.as_view(), name="profile"),
    path("profile/boost/", views.ProfileBoostView.as_view(), name="profile-boost"),
    path("profile/public/<uuid:user_id>/", views.PublicProfileView.as_view(), name="profile-public"),
    path("profile/photos/", views.PhotoListView.as_view(), name="profile-photos"),
    path("profile/photos/<uuid:photo_id>/", views.PhotoDetailView.as_view(), name="profile-photo-detail"),
    path("profile/photos/<uuid:photo_id>/primary/", views.PhotoPrimaryView.as_view(), name="profile-photo-primary"),
    path("profile/preferences/", views.PreferencesView.as_view(), name="profile-preferences"),
    path("active/", views.ActiveMembersView.as_view(), name="profile-active"),
]
