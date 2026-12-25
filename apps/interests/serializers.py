from django.utils.text import slugify
from rest_framework import serializers

from apps.interests.models import Interest


class InterestSerializer(serializers.ModelSerializer):
    class Meta:
        model = Interest
        fields = ("id", "name", "slug", "category")


class InterestWriteSerializer(serializers.ModelSerializer):
    class Meta:
        model = Interest
        fields = ("name", "category")

    def validate_name(self, value):
        return value.strip()

    def create(self, validated_data):
        validated_data["slug"] = slugify(validated_data["name"])
        return super().create(validated_data)
