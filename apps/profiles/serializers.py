"""Profile serializers."""
from datetime import timedelta

from django.utils import timezone
from rest_framework import serializers

from apps.interests.models import Interest
from apps.interests.serializers import InterestSerializer
from apps.profiles.models import (
    PhotoModerationStatus,
    Profile,
    ProfileLanguage,
    ProfilePhoto,
    ProfilePreference,
    RelationshipIntention,
)


class ProfileLanguageSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProfileLanguage
        fields = ("id", "code", "name")


class ProfileInterestSerializer(serializers.ModelSerializer):
    interest = InterestSerializer(read_only=True)

    class Meta:
        model = Profile.interests.through
        fields = ("interest",)


class ProfilePhotoSerializer(serializers.ModelSerializer):
    url = serializers.SerializerMethodField()
    card_url = serializers.SerializerMethodField()
    profile_url = serializers.SerializerMethodField()

    class Meta:
        model = ProfilePhoto
        fields = ("id", "url", "card_url", "profile_url", "is_primary", "order", "moderation_status", "created_at")
        read_only_fields = fields

    def _file_url(self, obj, field_name: str) -> str | None:
        request = self.context.get("request")
        if obj.moderation_status != PhotoModerationStatus.APPROVED:
            return None
        image = getattr(obj, field_name, None)
        if not image:
            return None
        try:
            url = image.url
        except (ValueError, OSError):
            return None
        return request.build_absolute_uri(url) if request else url

    def get_url(self, obj) -> str | None:
        return self._file_url(obj, "image")

    def get_card_url(self, obj) -> str | None:
        return self._file_url(obj, "card_image") or self.get_url(obj)

    def get_profile_url(self, obj) -> str | None:
        return self._file_url(obj, "profile_image") or self.get_url(obj)


class ProfilePreferenceSerializer(serializers.ModelSerializer):
    interests = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Interest.objects.filter(is_active=True), required=False
    )
    languages = serializers.PrimaryKeyRelatedField(
        many=True, queryset=ProfileLanguage.objects.all(), required=False
    )

    class Meta:
        model = ProfilePreference
        fields = (
            "age_min", "age_max", "max_distance_km", "relationship_intentions",
            "interests", "languages", "verified_only", "show_me",
            "global_discovery", "travel_mode_enabled",
        )

    def validate(self, attrs):
        age_min = attrs.get("age_min")
        age_max = attrs.get("age_max")
        if age_min is not None and age_max is not None and age_min > age_max:
            raise serializers.ValidationError({"age_max": "Must be greater than or equal to age_min."})

        max_distance = attrs.get("max_distance_km")
        request = self.context.get("request")
        user = getattr(request, "user", None)
        if max_distance is not None and user and getattr(user, "is_authenticated", False):
            from apps.subscriptions.services import discovery_distance_limit_km

            maximum = discovery_distance_limit_km(user)
            if maximum is not None and max_distance > maximum:
                raise serializers.ValidationError({
                    "max_distance_km": f"Your current plan allows a maximum discovery distance of {maximum} km."
                })

        # Travel Mode is an Elite feature. Enforce this on the preferences
        # endpoint as well as the dedicated TravelMode API so clients cannot
        # enable it by PATCHing this secondary field directly.
        if attrs.get("travel_mode_enabled") is True:
            request = self.context.get("request")
            user = getattr(request, "user", None)
            if user and getattr(user, "is_authenticated", False):
                from apps.subscriptions.models import EntitlementKey
                from apps.subscriptions.services import user_has_entitlement

                has_access, _ = user_has_entitlement(
                    user, EntitlementKey.TRAVEL_DISCOVERY.value,
                )
                if not has_access:
                    raise serializers.ValidationError({
                        "travel_mode_enabled": "Travel Mode requires an active Elite subscription."
                    })
        return attrs


class ProfileSerializer(serializers.ModelSerializer):
    interests = InterestSerializer(many=True, read_only=True)
    languages = ProfileLanguageSerializer(many=True, read_only=True)
    photos = ProfilePhotoSerializer(many=True, read_only=True)
    primary_photo = serializers.SerializerMethodField()
    age = serializers.IntegerField(read_only=True)
    completion_percent = serializers.IntegerField(read_only=True)
    preference = ProfilePreferenceSerializer(read_only=True)

    class Meta:
        model = Profile
        fields = (
            "id", "headline", "bio", "gender_identity", "relationship_intentions",
            "lifestyle", "interests", "languages", "photos", "primary_photo",
            "visibility", "is_discoverable", "is_incognito", "completion_percent",
            "city", "region", "country_code", "country", "last_active_at",
            "verification_level", "age", "preference", "created_at",
        )
        read_only_fields = (
            "id", "photos", "primary_photo", "completion_percent", "city",
            "region", "country_code", "country", "last_active_at",
            "verification_level", "age", "preference", "created_at",
        )

    def get_primary_photo(self, obj):
        photo = obj.primary_photo
        if not photo:
            return None
        return ProfilePhotoSerializer(photo, context=self.context).data

    def validate_relationship_intentions(self, value):
        valid = {c.value for c in RelationshipIntention}
        bad = [v for v in value if v not in valid]
        if bad:
            raise serializers.ValidationError(f"Invalid intentions: {bad}")
        return value


class ProfileUpdateSerializer(serializers.ModelSerializer):
    interests = serializers.PrimaryKeyRelatedField(
        many=True, queryset=Interest.objects.filter(is_active=True), required=False, write_only=True
    )
    languages = serializers.PrimaryKeyRelatedField(
        many=True, queryset=ProfileLanguage.objects.all(), required=False, write_only=True
    )

    class Meta:
        model = Profile
        fields = (
            "headline", "bio", "gender_identity", "relationship_intentions",
            "lifestyle", "interests", "languages", "visibility", "is_discoverable",
            "is_incognito",
        )

    def validate(self, attrs):
        if attrs.get("is_incognito") is True:
            request = self.context.get("request")
            if request and request.user.is_authenticated:
                from apps.subscriptions.models import EntitlementKey
                from apps.subscriptions.services import user_has_entitlement
                has, _ = user_has_entitlement(request.user, EntitlementKey.INCOGNITO.value)
                if not has:
                    raise serializers.ValidationError(
                        {"is_incognito": "Incognito mode requires a Premium or Elite subscription."}
                    )
        return attrs

    def validate_relationship_intentions(self, value):
        valid = {c.value for c in RelationshipIntention}
        bad = [v for v in value if v not in valid]
        if bad:
            raise serializers.ValidationError(f"Invalid intentions: {bad}")
        return value

    def update(self, instance, validated_data):
        interests = validated_data.pop("interests", None)
        languages = validated_data.pop("languages", None)
        instance = super().update(instance, validated_data)
        if interests is not None:
            instance.interests.set(interests)
        if languages is not None:
            instance.languages.set(languages)
        instance.refresh_completion()
        return instance


class PhotoUploadSerializer(serializers.Serializer):
    image = serializers.FileField(required=False)
    image_url = serializers.URLField(required=False, max_length=500)

    def validate(self, attrs):
        if bool(attrs.get("image")) == bool(attrs.get("image_url")):
            raise serializers.ValidationError(
                {"image": "Provide exactly one of 'image' (multipart) or 'image_url'."}
            )
        return attrs


NEW_MEMBER_WINDOW = timedelta(days=7)


class PublicProfileSerializer(serializers.ModelSerializer):
    """What other users see — no DOB, no private fields, coarse location only."""

    interests = InterestSerializer(many=True, read_only=True)
    primary_photo = serializers.SerializerMethodField()
    age = serializers.IntegerField(read_only=True)
    user_id = serializers.UUIDField(read_only=True)
    matched_with_viewer = serializers.SerializerMethodField()
    liked_by_viewer = serializers.SerializerMethodField()
    is_new_member = serializers.SerializerMethodField()

    class Meta:
        model = Profile
        fields = (
            "id", "user_id", "headline", "bio", "gender_identity", "relationship_intentions",
            "interests", "primary_photo", "city", "country", "age",
            "verification_level", "last_active_at", "completion_percent",
            "matched_with_viewer", "liked_by_viewer", "is_new_member",
        )
        read_only_fields = fields

    def get_is_new_member(self, obj) -> bool:
        return obj.created_at >= timezone.now() - NEW_MEMBER_WINDOW

    def get_matched_with_viewer(self, obj) -> bool:
        request = self.context.get("request")
        viewer = getattr(request, "user", None)
        if not viewer or not getattr(viewer, "is_authenticated", False):
            return False
        matched_ids = self.context.get("matched_ids")
        if matched_ids is not None:
            return obj.user_id in matched_ids
        from django.db.models import Q

        from apps.matchmaking.models import Match, MatchStatus

        return Match.objects.filter(status=MatchStatus.ACTIVE).filter(
            Q(user_a=viewer, user_b=obj.user) | Q(user_a=obj.user, user_b=viewer)
        ).exists()

    def get_liked_by_viewer(self, obj) -> bool:
        request = self.context.get("request")
        viewer = getattr(request, "user", None)
        if not viewer or not getattr(viewer, "is_authenticated", False):
            return False
        liked_ids = self.context.get("liked_ids")
        if liked_ids is not None:
            return obj.user_id in liked_ids
        from apps.matchmaking.models import Swipe, SwipeAction

        return Swipe.objects.filter(
            from_user=viewer, to_user=obj.user, action=SwipeAction.LIKE
        ).exists()

    def get_primary_photo(self, obj):
        photo = obj.primary_photo
        if not photo:
            return None
        return ProfilePhotoSerializer(photo, context=self.context).data
