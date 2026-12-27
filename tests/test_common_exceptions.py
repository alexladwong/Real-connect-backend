"""Regression coverage for traceable generic API failures."""
from types import SimpleNamespace

from apps.common.exceptions import exception_handler


def test_internal_error_response_includes_request_id():
    request = SimpleNamespace(request_id="request-test-123")

    response = exception_handler(
        RuntimeError("unexpected failure"),
        {"request": request, "view": None},
    )

    assert response.status_code == 500
    assert response.data["error"]["code"] == "internal_error"
    assert response.data["error"]["request_id"] == "request-test-123"
    assert response.data["error"]["message"] == "An unexpected error occurred."
