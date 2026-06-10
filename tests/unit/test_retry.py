# ABOUTME: Unit tests for retry decision logic, exponential backoff math with jitter,
# ABOUTME: and Retry-After header parsing.

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import httpx
import pytest

from cognitoforms._base import (
    compute_backoff,
    parse_retry_after,
    should_retry,
    should_retry_transport_error,
)


class TestShouldRetry:
    @pytest.mark.parametrize("method", ["GET", "DELETE", "PATCH", "POST"])
    def test_429_retried_for_all_methods(self, method):
        assert should_retry(method, 429) is True

    @pytest.mark.parametrize("status", [502, 503, 504])
    @pytest.mark.parametrize("method", ["GET", "DELETE", "PATCH"])
    def test_gateway_errors_retried_for_non_post(self, method, status):
        assert should_retry(method, status) is True

    @pytest.mark.parametrize("status", [502, 503, 504])
    def test_gateway_errors_not_retried_for_post(self, status):
        assert should_retry("POST", status) is False

    @pytest.mark.parametrize("status", [400, 401, 403, 404, 409, 500])
    @pytest.mark.parametrize("method", ["GET", "POST"])
    def test_other_statuses_never_retried(self, method, status):
        assert should_retry(method, status) is False


class TestShouldRetryTransportError:
    @pytest.mark.parametrize("method", ["GET", "DELETE", "PATCH", "POST"])
    @pytest.mark.parametrize("error_cls", [httpx.ConnectError, httpx.ConnectTimeout])
    def test_connect_failures_retried_for_all_methods(self, method, error_cls):
        # The connection was never established, so no request reached the server.
        assert should_retry_transport_error(method, error_cls("boom")) is True

    @pytest.mark.parametrize("method", ["GET", "DELETE", "PATCH"])
    @pytest.mark.parametrize("error_cls", [httpx.ReadTimeout, httpx.ReadError])
    def test_post_send_failures_retried_for_idempotent_methods(self, method, error_cls):
        assert should_retry_transport_error(method, error_cls("boom")) is True

    @pytest.mark.parametrize("error_cls", [httpx.ReadTimeout, httpx.ReadError])
    def test_post_send_failures_not_retried_for_post(self, error_cls):
        # The server may already have processed the request; a duplicate POST is unsafe.
        assert should_retry_transport_error("POST", error_cls("boom")) is False


class TestComputeBackoff:
    def test_exponential_growth_with_max_jitter(self):
        # rng returning 1.0 yields the full delay
        delays = [compute_backoff(attempt, rng=lambda: 1.0) for attempt in range(4)]
        assert delays == [0.5, 1.0, 2.0, 4.0]

    def test_capped_at_eight_seconds(self):
        assert compute_backoff(10, rng=lambda: 1.0) == 8.0

    def test_jitter_scales_delay_into_lower_half(self):
        # rng returning 0.0 yields half the full delay
        assert compute_backoff(2, rng=lambda: 0.0) == 1.0

    def test_jitter_stays_within_bounds(self):
        delay = compute_backoff(3)
        assert 2.0 <= delay <= 4.0


class TestParseRetryAfter:
    def test_integer_seconds(self):
        assert parse_retry_after("5") == 5.0

    def test_zero(self):
        assert parse_retry_after("0") == 0.0

    def test_float_seconds(self):
        assert parse_retry_after("2.5") == 2.5

    def test_http_date_in_future(self):
        future = datetime.now(UTC) + timedelta(seconds=60)
        value = parse_retry_after(format_datetime(future, usegmt=True))
        assert value is not None
        assert 50.0 <= value <= 61.0

    def test_http_date_in_past_clamps_to_zero(self):
        past = datetime.now(UTC) - timedelta(seconds=60)
        assert parse_retry_after(format_datetime(past, usegmt=True)) == 0.0

    def test_garbage_returns_none(self):
        assert parse_retry_after("soon") is None

    def test_none_returns_none(self):
        assert parse_retry_after(None) is None

    def test_negative_number_clamps_to_zero(self):
        assert parse_retry_after("-3") == 0.0
