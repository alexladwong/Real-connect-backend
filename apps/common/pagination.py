
from rest_framework.pagination import CursorPagination as DRFCursorPagination
from rest_framework.response import Response


class CursorPagination(DRFCursorPagination):
    """Cursor pagination ordered by created_at descending by default."""

    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = "-created_at"


class UUIDCursorPagination(DRFCursorPagination):
    page_size = 20
    page_size_query_param = "page_size"
    max_page_size = 100
    ordering = "-created_at"


def api_response(data=None, *, message: str | None = None, status: int = 200, **extra) -> Response:
    """Consistent JSON envelope for API responses."""
    payload: dict = {"data": data}
    if message:
        payload["message"] = message
    payload.update(extra)
    return Response(payload, status=status)
