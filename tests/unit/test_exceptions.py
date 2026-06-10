# ABOUTME: Unit tests for the exception hierarchy, status-code-to-class mapping,
# ABOUTME: and defensive parsing of error response bodies.

import httpx
import pytest

from cognitoforms.exceptions import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    CognitoFormsAPIError,
    CognitoFormsError,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
    error_class_for_status,
    error_from_response,
)


class TestHierarchy:
    def test_api_error_is_cognitoforms_error(self):
        assert issubclass(CognitoFormsAPIError, CognitoFormsError)

    @pytest.mark.parametrize(
        "cls",
        [
            BadRequestError,
            AuthenticationError,
            PermissionDeniedError,
            NotFoundError,
            ConflictError,
            RateLimitError,
            ServerError,
        ],
    )
    def test_subclasses_of_api_error(self, cls):
        assert issubclass(cls, CognitoFormsAPIError)

    def test_construction_carries_fields(self):
        response = httpx.Response(400, request=httpx.Request("GET", "https://x/api/forms"))
        err = CognitoFormsAPIError(
            status_code=400,
            message="Bad input",
            error_type="ValidationError",
            support_code="ABC123",
            data={"Field": "Name"},
            response=response,
        )
        assert err.status_code == 400
        assert err.message == "Bad input"
        assert err.error_type == "ValidationError"
        assert err.support_code == "ABC123"
        assert err.data == {"Field": "Name"}
        assert err.response is response
        assert "Bad input" in str(err)

    def test_rate_limit_error_carries_retry_after(self):
        err = RateLimitError(status_code=429, message="slow down", retry_after=2.5)
        assert err.retry_after == 2.5

    def test_rate_limit_error_retry_after_defaults_to_none(self):
        err = RateLimitError(status_code=429, message="slow down")
        assert err.retry_after is None

    def test_connection_error_is_cognitoforms_error_but_not_api_error(self):
        assert issubclass(APIConnectionError, CognitoFormsError)
        assert not issubclass(APIConnectionError, CognitoFormsAPIError)

    def test_connection_error_is_importable_from_package_root(self):
        import cognitoforms

        assert cognitoforms.APIConnectionError is APIConnectionError


class TestStatusMapping:
    @pytest.mark.parametrize(
        ("status", "cls"),
        [
            (400, BadRequestError),
            (401, AuthenticationError),
            (403, PermissionDeniedError),
            (404, NotFoundError),
            (409, ConflictError),
            (429, RateLimitError),
            (500, ServerError),
            (502, ServerError),
            (503, ServerError),
            (504, ServerError),
        ],
    )
    def test_known_statuses(self, status, cls):
        assert error_class_for_status(status) is cls

    @pytest.mark.parametrize("status", [402, 405, 418, 422])
    def test_unknown_4xx_maps_to_generic_api_error(self, status):
        assert error_class_for_status(status) is CognitoFormsAPIError


def _response(status: int, *, content: bytes = b"", headers: dict | None = None, json=None):
    request = httpx.Request("GET", "https://www.cognitoforms.com/api/forms")
    if json is not None:
        return httpx.Response(status, json=json, headers=headers, request=request)
    return httpx.Response(status, content=content, headers=headers, request=request)


class TestErrorFromResponse:
    def test_parses_full_error_body(self):
        resp = _response(
            400,
            json={
                "Message": "Invalid entry",
                "Type": "ValidationError",
                "SupportCode": "SUP-1",
                "Data": {"Field": "Email"},
            },
        )
        err = error_from_response(resp)
        assert isinstance(err, BadRequestError)
        assert err.message == "Invalid entry"
        assert err.error_type == "ValidationError"
        assert err.support_code == "SUP-1"
        assert err.data == {"Field": "Email"}
        assert err.status_code == 400

    def test_empty_body_falls_back_to_status_message(self):
        err = error_from_response(_response(404))
        assert isinstance(err, NotFoundError)
        assert err.message
        assert "404" in err.message
        assert err.error_type is None
        assert err.support_code is None
        assert err.data is None

    def test_html_body_is_not_treated_as_json(self):
        err = error_from_response(_response(500, content=b"<html><body>Server Error</body></html>"))
        assert isinstance(err, ServerError)
        assert "500" in err.message

    def test_non_dict_json_body_is_tolerated(self):
        err = error_from_response(_response(400, json=["weird"]))
        assert isinstance(err, BadRequestError)
        assert "400" in err.message

    def test_rate_limit_parses_retry_after_header(self):
        err = error_from_response(
            _response(429, json={"Message": "Too many"}, headers={"Retry-After": "7"})
        )
        assert isinstance(err, RateLimitError)
        assert err.retry_after == 7.0

    def test_rate_limit_without_retry_after_header(self):
        err = error_from_response(_response(429))
        assert isinstance(err, RateLimitError)
        assert err.retry_after is None

    def test_response_is_attached(self):
        resp = _response(403)
        err = error_from_response(resp)
        assert err.response is resp
