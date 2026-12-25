"""Helpers for documenting the ``api_response`` envelope with drf-spectacular.

Every successful API response is ``{"data": ..., "message": ...?}`` and every
error is ``{"error": {"code", "message", "details", "request_id"}}``. These
helpers wrap a data serializer in that envelope so generated OpenAPI schemas
describe real payloads instead of empty objects.
"""
from drf_spectacular.utils import inline_serializer
from rest_framework import serializers


def _as_field(serializer):
    """Accept a serializer class or instance and return a field instance."""
    if isinstance(serializer, type):
        return serializer()
    return serializer


def envelope(name, data=None):
    """Build an inline serializer matching the api_response success envelope.

    ``data`` may be a serializer class/instance, or an ``inline_serializer``
    describing composite payloads such as ``{"user": ..., "mfa_required": ...}``.
    """
    fields = {"message": serializers.CharField(required=False)}
    if data is not None:
        fields["data"] = _as_field(data)
    return inline_serializer(name, fields)


def ok(data=None, name="Response"):
    """``{200: envelope}`` for ``extend_schema(responses=...)``."""
    return {200: envelope(name, data)}


def created(data=None, name="CreatedResponse"):
    """``{201: envelope}`` for ``extend_schema(responses=...)``."""
    return {201: envelope(name, data)}
