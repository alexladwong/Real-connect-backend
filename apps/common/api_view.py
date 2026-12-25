"""Base API view that gives drf-spectacular a serializer to document.

All views in this project return a consistent ``api_response`` envelope with
ad-hoc payloads, so a bare ``Serializer`` is used purely to keep endpoints in
the generated OpenAPI schema. Views with a concrete request serializer should
set ``serializer_class`` explicitly.
"""
from rest_framework import serializers
from rest_framework.views import APIView


class ApiView(APIView):
    serializer_class = serializers.Serializer
