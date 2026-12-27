"""Tests for response patterns utility functions."""

import pytest
from fastapi import HTTPException

from app.common.api.utils.response_patterns import ResponsePatterns


class TestResponsePatterns:
    """Test cases for response patterns utility functions."""

    def test_raise_not_found(self) -> None:
        """Test raising a not found exception."""
        with pytest.raises(HTTPException) as exc_info:
            ResponsePatterns.raise_not_found("Resource", 123)
        e = exc_info.value
        assert e.status_code == 404
        assert isinstance(e.detail, dict)
        assert "message" in e.detail
        assert "error_code" in e.detail
        assert "Resource" in e.detail["message"]
        assert "123" in e.detail["message"]
        assert e.detail["error_code"] == "NOT_FOUND"

    def test_raise_unauthorized(self) -> None:
        """Test raising an unauthorized exception."""
        with pytest.raises(HTTPException) as exc_info:
            ResponsePatterns.raise_unauthorized("Authentication required")
        e = exc_info.value
        assert e.status_code == 401
        assert isinstance(e.detail, str)
        assert "Authentication required" in e.detail

    def test_raise_forbidden(self) -> None:
        """Test raising a forbidden exception."""
        with pytest.raises(HTTPException) as exc_info:
            ResponsePatterns.raise_forbidden("Access denied")
        e = exc_info.value
        assert e.status_code == 403
        assert isinstance(e.detail, dict)
        assert "message" in e.detail
        assert "error_code" in e.detail
        assert "Access denied" in e.detail["message"]
        assert e.detail["error_code"] == "FORBIDDEN"

    def test_raise_bad_request(self) -> None:
        """Test raising a bad request exception."""
        with pytest.raises(HTTPException) as exc_info:
            ResponsePatterns.raise_bad_request("Invalid input")
        e = exc_info.value
        assert e.status_code == 400
        assert isinstance(e.detail, dict)
        assert "message" in e.detail
        assert "error_code" in e.detail
        assert "Invalid input" in e.detail["message"]
        assert e.detail["error_code"] == "BAD_REQUEST"

    def test_raise_conflict(self) -> None:
        """Test raising a conflict exception."""
        with pytest.raises(HTTPException) as exc_info:
            ResponsePatterns.raise_conflict("Resource already exists")
        e = exc_info.value
        assert e.status_code == 409
        assert isinstance(e.detail, dict)
        assert "message" in e.detail
        assert "error_code" in e.detail
        assert "Resource already exists" in e.detail["message"]
        assert e.detail["error_code"] == "CONFLICT"

    def test_raise_validation_error(self) -> None:
        """Test raising a validation error exception."""
        with pytest.raises(HTTPException) as exc_info:
            ResponsePatterns.raise_validation_error("Validation failed")
        e = exc_info.value
        assert e.status_code == 422
        assert isinstance(e.detail, dict)
        assert "message" in e.detail
        assert "error_code" in e.detail
        assert "Validation failed" in e.detail["message"]
        assert e.detail["error_code"] == "VALIDATION_ERROR"

    def test_raise_internal_server_error(self) -> None:
        """Test raising an internal server error exception."""
        with pytest.raises(HTTPException) as exc_info:
            ResponsePatterns.raise_internal_server_error("Server error")
        e = exc_info.value
        assert e.status_code == 500
        assert isinstance(e.detail, dict)
        assert "message" in e.detail
        assert "error_code" in e.detail
        assert "Server error" in e.detail["message"]
        assert e.detail["error_code"] == "INTERNAL_ERROR"
