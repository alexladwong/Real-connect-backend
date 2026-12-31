"""Profile views and selectors."""
import logging
from datetime import timedelta

from django.conf import settings
from django.core.files.base import ContentFile
from django.db.models import Q
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import status
from rest_framework.response import Response

from apps.accounts.models import AccountStatus
from apps.common.pagination import api_response
from apps.common.permissions import IsActiveAccount
from apps.discovery import selectors
from apps.profiles import services, boosts
from apps.safety.models import Block
from apps.profiles.models import (
    PhotoModerationStatus,
    Profile,
    ProfilePhoto,
    ProfilePreference,
    ProfileVisibility,
)
from apps.common.api_view import ApiView
from drf_spectacular.utils import extend_schema, inline_serializer

from apps.common.schema import created, ok
from apps.profiles.serializers import (
    PhotoUploadSerializer,
    ProfilePhotoSerializer,
    ProfilePreferenceSerializer,
    ProfileSerializer,
    ProfileUpdateSerializer,
    PublicProfileSerializer,
)

logger = logging.getLogger(__name__)


def get_or_create_profile(user) -> Profile:
    profile, _ = Profile.objects.get_or_create(user=user)
    return profile


class ProfileView(ApiView):
    """Singleton profile resource for the authenticated user."""

    permission_classes = [IsActiveAccount]

    def _profile(self):
        return get_or_create_profile(self.request.user)

    @extend_schema(responses=ok(inline_serializer("ProfileData", {"profile": ProfileSerializer()}), "ProfileResponse"))
    def get(self, request):
        profile = self._profile()
        profile.last_active_at = timezone.now()
        profile.save(update_fields=["last_active_at"])
        return api_response({"profile": ProfileSerializer(profile, context={"request": request}).data})

    @extend_schema(
        request=ProfileUpdateSerializer,
        responses=ok(inline_serializer("ProfileData", {"profile": ProfileSerializer()}), "ProfilePatchResponse"),
    )
    def patch(self, request):
        profile = self._profile()
        serializer = ProfileUpdateSerializer(
            profile, data=request.data, partial=True, context={"request": request}
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        profile.refresh_from_db()
        return api_response({"profile": ProfileSerializer(profile, context={"request": request}).data})


class PublicProfileView(ApiView):
    """Public view of another user's profile (respects visibility)."""

    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("PublicProfileData", {"profile": PublicProfileSerializer()}), "PublicProfileResponse"))
    def get(self, request, user_id):
        profile = get_object_or_404(
            Profile.objects.select_related("user").prefetch_related("interests", "photos"),
            user_id=user_id,
        )
        if (
            not profile.is_discoverable
            or profile.visibility == ProfileVisibility.PRIVATE
            or not profile.user.can_authenticate
            or profile.user_id == request.user.id
            or not selectors.profile_is_verified(profile)
        ):
            return Response(
                {"error": {"code": "not_found", "message": "Profile not found."}},
                status=status.HTTP_404_NOT_FOUND,
            )
        return api_response({"profile": PublicProfileSerializer(profile, context={"request": request}).data})


ACTIVE_MEMBERS_WINDOW = timedelta(minutes=15)
ACTIVE_MEMBERS_LIMIT = 24


class ActiveMembersView(ApiView):
    """Members active within the last ACTIVE_MEMBERS_WINDOW.

    Powers the "Active now" strips on web and mobile. Returns public
    profiles ordered by most recent activity; blocked members in either
    direction and the viewer themself are excluded.
    """

    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(inline_serializer("ActiveMembersData", {"members": PublicProfileSerializer(many=True)}), "ActiveMembersResponse"))
    def get(self, request):
        cutoff = timezone.now() - ACTIVE_MEMBERS_WINDOW
        blocked_ids = set(
            Block.objects.filter(blocker=request.user).values_list("blocked_id", flat=True)
        ) | set(
            Block.objects.filter(blocked=request.user).values_list("blocker_id", flat=True)
        )
        profiles = (
            Profile.objects.filter(
                is_discoverable=True,
                is_incognito=False,
                visibility=ProfileVisibility.PUBLIC,
                last_active_at__gte=cutoff,
                user__status=AccountStatus.ACTIVE,
                user__deleted_at__isnull=True,
            )
            .filter(
                Q(user__email_verified_at__isnull=False)
                | Q(verification_level__in=selectors.VERIFIED_DISCOVERY_LEVELS)
            )
            .exclude(user=request.user)
            .exclude(user_id__in=blocked_ids)
            .select_related("user")
            .prefetch_related("interests", "photos", "languages")
            .order_by("-last_active_at")[:ACTIVE_MEMBERS_LIMIT]
        )
        return api_response(
            {
                "members": PublicProfileSerializer(
                    profiles, many=True, context={"request": request}
                ).data,
                "window_minutes": int(ACTIVE_MEMBERS_WINDOW.total_seconds() // 60),
            }
        )


class PhotoListView(ApiView):
    serializer_class = PhotoUploadSerializer
    permission_classes = [IsActiveAccount]

    @extend_schema(
        request=PhotoUploadSerializer,
        responses=created(inline_serializer("PhotoData", {"photo": ProfilePhotoSerializer()}), "PhotoUploadResponse"),
    )
    def post(self, request):
        profile = get_or_create_profile(request.user)
        if profile.photos.count() >= services.MAX_PHOTOS_PER_PROFILE:
            return Response(
                {"error": {"code": "photo_limit", "message": f"Maximum {services.MAX_PHOTOS_PER_PROFILE} photos allowed."}},
                status=status.HTTP_400_BAD_REQUEST,
            )
        serializer = PhotoUploadSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if serializer.validated_data.get("image_url"):
            upload = services.fetch_remote_photo(serializer.validated_data["image_url"])
        else:
            upload = serializer.validated_data["image"]
        clean_bytes, ext = services.validate_and_clean_photo(upload)

        photo = ProfilePhoto.objects.create(
            profile=profile,
            image=ContentFile(clean_bytes, name=f"photo.{ext}"),
            moderation_status=(
                PhotoModerationStatus.APPROVED
                if settings.PROFILE_PHOTO_AUTO_APPROVE
                else PhotoModerationStatus.PENDING
            ),
        )
        if not profile.photos.exclude(id=photo.id).exists():
            photo.is_primary = True
            photo.save(update_fields=["is_primary"])
        profile.refresh_completion()
        return api_response(
            {"photo": ProfilePhotoSerializer(photo, context={"request": request}).data},
            status=status.HTTP_201_CREATED,
        )


class PhotoDetailView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="PhotoDeleteResponse"))
    def delete(self, request, photo_id):
        profile = get_or_create_profile(request.user)
        photo = get_object_or_404(ProfilePhoto, id=photo_id, profile=profile)
        was_primary = photo.is_primary
        photo.image.delete(save=False)
        photo.delete()
        if was_primary:
            next_photo = profile.photos.order_by("order", "created_at").first()
            if next_photo:
                next_photo.is_primary = True
                next_photo.save(update_fields=["is_primary"])
        profile.refresh_completion()
        return api_response(message="Photo removed.")


class PhotoPrimaryView(ApiView):
    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="PhotoPrimaryResponse"))
    def post(self, request, photo_id):
        profile = get_or_create_profile(request.user)
        photo = get_object_or_404(ProfilePhoto, id=photo_id, profile=profile)
        profile.photos.filter(is_primary=True).update(is_primary=False)
        photo.is_primary = True
        photo.save(update_fields=["is_primary"])
        return api_response(message="Primary photo updated.")


class PreferencesView(ApiView):
    permission_classes = [IsActiveAccount]

    def _pref(self, request):
        profile = get_or_create_profile(request.user)
        pref, _ = ProfilePreference.objects.get_or_create(profile=profile)
        return pref

    @extend_schema(responses=ok(inline_serializer("PreferencesData", {"preferences": ProfilePreferenceSerializer()}), "PreferencesResponse"))
    def get(self, request):
        return api_response({"preferences": ProfilePreferenceSerializer(self._pref(request)).data})

    @extend_schema(
        request=ProfilePreferenceSerializer,
        responses=ok(inline_serializer("PreferencesData", {"preferences": ProfilePreferenceSerializer()}), "PreferencesPatchResponse"),
    )
    def patch(self, request):
        pref = self._pref(request)
        serializer = ProfilePreferenceSerializer(
            pref, data=request.data, partial=True, context={"request": request},
        )
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return api_response({"preferences": ProfilePreferenceSerializer(pref).data})


class ProfileBoostView(ApiView):
    """Elite member profile boost status and activation."""

    permission_classes = [IsActiveAccount]

    @extend_schema(responses=ok(name="ProfileBoostStatusResponse"))
    def get(self, request):
        return api_response({"boost": boosts.profile_boost_status(request.user)})

    @extend_schema(responses=ok(name="ProfileBoostActivationResponse"))
    def post(self, request):
        boosts.activate_profile_boost(request.user)
        return api_response({"boost": boosts.profile_boost_status(request.user)})