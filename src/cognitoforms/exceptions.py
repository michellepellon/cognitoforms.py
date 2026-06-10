# ABOUTME: Exception hierarchy for the Cognito Forms API client, including the
# ABOUTME: status-code-to-class mapping and defensive parsing of error response bodies.

from __future__ import annotations

from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import httpx


class CognitoFormsError(Exception):
    """Base class for all errors raised by this library."""


class APIConnectionError(CognitoFormsError):
    """A transport-level failure: the request never produced an HTTP response.

    Raised with the underlying httpx error attached as __cause__.
    """


class CognitoFormsAPIError(CognitoFormsError):
    """An error response returned by the Cognito Forms API."""

    def __init__(
        self,
        *,
        status_code: int,
        message: str,
        error_type: str | None = None,
        support_code: str | None = None,
        data: Any = None,
        response: httpx.Response | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.message = message
        self.error_type = error_type
        self.support_code = support_code
        self.data = data
        self.response = response


class BadRequestError(CognitoFormsAPIError):
    """HTTP 400: the request was malformed or failed validation."""


class AuthenticationError(CognitoFormsAPIError):
    """HTTP 401: the API key is missing, invalid, or expired."""


class PermissionDeniedError(CognitoFormsAPIError):
    """HTTP 403: the API key lacks the required scopes."""


class NotFoundError(CognitoFormsAPIError):
    """HTTP 404: the requested form, entry, or resource does not exist."""


class ConflictError(CognitoFormsAPIError):
    """HTTP 409: the update conflicts with the current state of the entry."""


class RateLimitError(CognitoFormsAPIError):
    """HTTP 429: too many requests; honors the Retry-After header when present."""

    def __init__(self, *, retry_after: float | None = None, **kwargs: Any) -> None:
        super().__init__(**kwargs)
        self.retry_after = retry_after


class ServerError(CognitoFormsAPIError):
    """HTTP 5xx: the API encountered an internal error."""


_STATUS_TO_ERROR: dict[int, type[CognitoFormsAPIError]] = {
    400: BadRequestError,
    401: AuthenticationError,
    403: PermissionDeniedError,
    404: NotFoundError,
    409: ConflictError,
    429: RateLimitError,
}


def error_class_for_status(status_code: int) -> type[CognitoFormsAPIError]:
    """Return the exception class for an HTTP status code."""
    if status_code in _STATUS_TO_ERROR:
        return _STATUS_TO_ERROR[status_code]
    if status_code >= 500:
        return ServerError
    return CognitoFormsAPIError


def parse_retry_after(value: str | None) -> float | None:
    """Parse a Retry-After header (seconds or HTTP-date) into seconds, or None."""
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        pass
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def error_from_response(response: httpx.Response) -> CognitoFormsAPIError:
    """Build the appropriate exception from an error response.

    The API documents an error body of {"Message", "Type", "SupportCode", "Data"},
    but bodies may be empty or non-JSON, so parsing is defensive.
    """
    status_code = response.status_code
    message: str | None = None
    error_type: str | None = None
    support_code: str | None = None
    data: Any = None

    try:
        body = response.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        raw_message = body.get("Message")
        if isinstance(raw_message, str) and raw_message:
            message = raw_message
        error_type = body.get("Type")
        support_code = body.get("SupportCode")
        data = body.get("Data")

    if message is None:
        reason = response.reason_phrase or "error"
        message = f"HTTP {status_code}: {reason}"

    cls = error_class_for_status(status_code)
    kwargs: dict[str, Any] = {
        "status_code": status_code,
        "message": message,
        "error_type": error_type,
        "support_code": support_code,
        "data": data,
        "response": response,
    }
    if cls is RateLimitError:
        kwargs["retry_after"] = parse_retry_after(response.headers.get("Retry-After"))
    return cls(**kwargs)
