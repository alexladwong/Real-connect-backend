"""Custom DRF exception handler producing a consistent error envelope."""
import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions, status
from rest_framework.response import Response
from rest_framework.views import exception_handler as drf_exception_handler

logger = logging.getLogger(__name__)


def exception_handler(exc, context):
    if isinstance(exc, Http404):
        exc = exceptions.NotFound()
    elif isinstance(exc, DjangoPermissionDenied):
        exc = exceptions.PermissionDenied()

    response = drf_exception_handler(exc, context)
    if response is None:
        request = context.get("request")
        request_id = getattr(request, "request_id", None) if request else None
        logger.exception(
            "Unhandled API exception (request_id=%s)", request_id, exc_info=exc,
        )
        return Response(
            {
                "error": {
                    "code": "internal_error",
                    "message": "An unexpected error occurred.",
                    "request_id": request_id,
                }
            },
            status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )

    request = context.get("request")
    request_id = getattr(request, "request_id", None) if request else None
    detail = response.data
    code = getattr(exc, "default_code", "error")
    message = detail.get("detail") if isinstance(detail, dict) else str(detail)
    if not message and isinstance(detail, dict):
        # Field-level validation errors: surface the first message so clients
        # can show something meaningful instead of "Request failed."
        first = next(iter(detail.values()), None)
        if isinstance(first, (list, tuple)):
            first = first[0] if first else None
        if first:
            message = str(first)

    response.data = {
        "error": {
            "code": code,
            "message": message if message else "Request failed.",
            "details": detail if isinstance(detail, dict) else None,
            "request_id": request_id,
        }
    }
    return response
