# ABOUTME: Shared machinery for the sync and async clients: retry/backoff math,
# ABOUTME: API key resolution, and single-source request specs for every endpoint.

from __future__ import annotations

import logging
import os
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from importlib import metadata
from typing import IO, Any, Literal, cast
from urllib.parse import quote, urlsplit

import httpx

from .exceptions import APIConnectionError, CognitoFormsError, parse_retry_after

__all__ = [
    "DEFAULT_BASE_URL",
    "compute_backoff",
    "parse_retry_after",
    "should_retry",
    "should_retry_transport_error",
]

# Never logs the Authorization header, the API key, or request/response bodies
# (bodies may contain form PII).
logger = logging.getLogger("cognitoforms")

DEFAULT_BASE_URL = "https://www.cognitoforms.com/api"
BACKOFF_BASE = 0.5
BACKOFF_CAP = 8.0
_RETRYABLE_GATEWAY_STATUSES = frozenset({502, 503, 504})
# The connection was never established, so the server cannot have seen the request.
_CONNECT_FAILURES = (httpx.ConnectError, httpx.ConnectTimeout)

try:
    __version__ = metadata.version("cognitoforms")
except metadata.PackageNotFoundError:  # pragma: no cover - package is always installed in tests
    __version__ = "0.0.0"

USER_AGENT = f"cognitoforms-python/{__version__}"


def resolve_api_key(api_key: str | None) -> str:
    """Return the explicit API key, fall back to COGNITOFORMS_API_KEY, or raise."""
    if api_key is not None:
        return api_key
    env_key = os.environ.get("COGNITOFORMS_API_KEY")
    if env_key:
        return env_key
    raise CognitoFormsError(
        "No API key provided. Pass api_key= to the client or set the "
        "COGNITOFORMS_API_KEY environment variable."
    )


def should_retry(method: str, status_code: int) -> bool:
    """Whether a request is safe to retry for the given method and status.

    429 means the request was not processed, so it is retryable for every method
    including POST. Gateway errors (502/503/504) are retried only for methods
    where a duplicate side effect is impossible.
    """
    if status_code == 429:
        return True
    return status_code in _RETRYABLE_GATEWAY_STATUSES and method.upper() != "POST"


def should_retry_transport_error(method: str, error: httpx.TransportError) -> bool:
    """Whether a request is safe to retry after the given transport failure.

    Connect failures are retryable for every method because no request reached
    the server. Other transport errors (e.g. a read timeout) mean the server may
    already have processed the request, so they follow the same rule as gateway
    errors: retried for every method except POST.
    """
    if isinstance(error, _CONNECT_FAILURES):
        return True
    return method.upper() != "POST"


def connection_error(method: str, url: str, error: httpx.TransportError) -> APIConnectionError:
    """Build the APIConnectionError that wraps a transport failure."""
    detail = str(error) or type(error).__name__
    return APIConnectionError(f"{type(error).__name__} during {method} {url}: {detail}")


def compute_backoff(attempt: int, *, rng: Callable[[], float] = random.random) -> float:
    """Exponential backoff with jitter: base 0.5s doubling per attempt, capped at 8s.

    Jitter scales the delay uniformly between 50% and 100% of the full value.
    """
    full = min(BACKOFF_BASE * (2.0**attempt), BACKOFF_CAP)
    return full * (0.5 + 0.5 * rng())


def encode_path_segment(value: str) -> str:
    """Percent-encode an id for safe use as a single URL path segment."""
    return quote(str(value), safe="")


def isoformat_param(value: datetime | str | None) -> str | None:
    """Serialize a datetime to ISO 8601; pass strings (and None) through unchanged."""
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def odata_query(select: str | Sequence[str] | None, count: bool) -> dict[str, Any]:
    """Build OData query params: $select (comma-joined, case-sensitive) and $count.

    Absent options are omitted entirely so the request carries no empty params.
    """
    params: dict[str, Any] = {}
    if select is not None:
        params["$select"] = select if isinstance(select, str) else ",".join(select)
    if count:
        params["$count"] = "true"
    return params


def same_origin(url: str, base_url: str) -> bool:
    """True when url shares scheme and host (incl. port) with base_url.

    Follow-up requests to server-provided URLs carry the Authorization
    header, so they must never leave the API's origin.
    """
    a, b = urlsplit(url), urlsplit(base_url)
    return (a.scheme, a.netloc) == (b.scheme, b.netloc)


def odata_page(payload: Any) -> tuple[list[dict[str, Any]], str | None]:
    """Extract the row list and follow-up nextLink from an OData response payload.

    Raises CognitoFormsError when the payload has no "value" list, which means
    the response is not the documented OData shape.
    """
    value = payload.get("value") if isinstance(payload, dict) else None
    if not isinstance(value, list):
        raise CognitoFormsError('OData response has no "value" list')
    next_link = payload.get("@odata.nextLink")
    return value, next_link if isinstance(next_link, str) else None


def file_content(file: bytes | IO[bytes]) -> bytes:
    """Materialize file input as bytes so the body can be rebuilt on retry."""
    if isinstance(file, bytes):
        return file
    return file.read()


@dataclass
class RequestSpec:
    """A fully-described API request, independent of sync/async transport."""

    method: str
    path: str
    params: dict[str, Any] | None = None
    json: Any = None
    files: dict[str, Any] | None = None
    data: dict[str, Any] | None = None
    expects: Literal["json", "bytes", "none"] = "json"
    headers: dict[str, str] = field(default_factory=dict)


class EndpointSpecs:
    """Builds a RequestSpec for each Cognito Forms API endpoint.

    Both clients delegate here so each endpoint is defined exactly once.
    """

    def _spec_list_forms(self) -> RequestSpec:
        return RequestSpec("GET", "/forms")

    def _spec_get_form_schema(
        self, form_id: str, *, for_input: bool, include_links: bool
    ) -> RequestSpec:
        params: dict[str, Any] = {}
        if for_input:
            params["input"] = "true"
        if include_links:
            params["includeLinks"] = "true"
        return RequestSpec(
            "GET", f"/forms/{encode_path_segment(form_id)}/schema", params=params or None
        )

    def _spec_create_entry(self, form_id: str, entry: dict[str, Any]) -> RequestSpec:
        return RequestSpec("POST", f"/forms/{encode_path_segment(form_id)}/entries", json=entry)

    def _spec_get_entry(self, form_id: str, entry_id: str) -> RequestSpec:
        return RequestSpec(
            "GET",
            f"/forms/{encode_path_segment(form_id)}/entries/{encode_path_segment(entry_id)}",
        )

    def _spec_update_entry(self, form_id: str, entry_id: str, entry: dict[str, Any]) -> RequestSpec:
        return RequestSpec(
            "PATCH",
            f"/forms/{encode_path_segment(form_id)}/entries/{encode_path_segment(entry_id)}",
            json=entry,
        )

    def _spec_delete_entry(self, form_id: str, entry_id: str) -> RequestSpec:
        return RequestSpec(
            "DELETE",
            f"/forms/{encode_path_segment(form_id)}/entries/{encode_path_segment(entry_id)}",
            expects="none",
        )

    def _spec_list_view_entries(
        self,
        form_id: str,
        view_id: str,
        *,
        select: str | Sequence[str] | None = None,
        count: bool = False,
    ) -> RequestSpec:
        params = odata_query(select, count)
        return RequestSpec(
            "GET",
            f"/odata/Forms({encode_path_segment(form_id)})"
            f"/Views({encode_path_segment(view_id)})/Entries",
            params=params or None,
        )

    def _spec_absolute_url(self, url: str) -> RequestSpec:
        """A GET of a server-provided absolute URL (e.g. an OData @odata.nextLink)."""
        return RequestSpec("GET", url)

    def _spec_import_entries(
        self,
        form_id: str,
        file: bytes | IO[bytes],
        filename: str,
        *,
        import_mode: str,
        email: str | None,
    ) -> RequestSpec:
        data: dict[str, Any] = {"ImportMode": import_mode}
        if email is not None:
            data["Email"] = email
        return RequestSpec(
            "POST",
            f"/forms/{encode_path_segment(form_id)}/import-entries",
            files={"File": (filename, file_content(file))},
            data=data,
        )

    def _spec_get_import_status(self, form_id: str, import_id: str) -> RequestSpec:
        return RequestSpec(
            "GET",
            f"/forms/{encode_path_segment(form_id)}/import-status/{encode_path_segment(import_id)}",
        )

    def _spec_get_document(self, form_id: str, entry_id: str, template_id: str) -> RequestSpec:
        return RequestSpec(
            "GET",
            f"/forms/{encode_path_segment(form_id)}/entries/{encode_path_segment(entry_id)}"
            f"/documents/{encode_path_segment(template_id)}",
            expects="bytes",
        )

    def _spec_upload_file(
        self, file: bytes | IO[bytes], filename: str, content_type: str | None
    ) -> RequestSpec:
        content = file_content(file)
        part: tuple[str, bytes] | tuple[str, bytes, str]
        if content_type is not None:
            part = (filename, content, content_type)
        else:
            part = (filename, content)
        return RequestSpec("POST", "/files", files={"File": part})

    def _spec_get_file(self, form_id: str, entry_id: str, file_id: str) -> RequestSpec:
        return RequestSpec(
            "GET",
            f"/forms/{encode_path_segment(form_id)}/entries/{encode_path_segment(entry_id)}"
            f"/files/{encode_path_segment(file_id)}",
            expects="bytes",
        )

    def _spec_set_public_link_availability(
        self,
        form_id: str,
        *,
        start: datetime | str | None,
        end: datetime | str | None,
        message: str | None,
    ) -> RequestSpec:
        body: dict[str, Any] = {}
        if start is not None:
            body["Start"] = isoformat_param(start)
        if end is not None:
            body["End"] = isoformat_param(end)
        if message is not None:
            body["Message"] = message
        return RequestSpec(
            "POST",
            f"/forms/{encode_path_segment(form_id)}/public-link-availability",
            json=body,
        )


class BaseClient(EndpointSpecs):
    """State and retry policy shared by the sync and async clients."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        self.api_key = resolve_api_key(api_key)
        self.base_url = base_url
        self.timeout = timeout
        self.max_retries = max_retries

    def _default_headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "User-Agent": USER_AGENT,
        }

    def _url(self, path: str) -> str:
        """Absolute URL for a request path, for error messages and logging.

        Absolute http(s) URLs (e.g. an OData nextLink) pass through unchanged.
        """
        if path.startswith(("http://", "https://")):
            return path
        return self.base_url.rstrip("/") + path

    def _retry_delay(
        self, method: str, status_code: int, retry_after: str | None, attempt: int
    ) -> float | None:
        """Seconds to wait before retrying, or None if the request must not be retried."""
        if attempt >= self.max_retries or not should_retry(method, status_code):
            return None
        if status_code == 429:
            delay = parse_retry_after(retry_after)
            if delay is not None:
                return delay
        return compute_backoff(attempt)

    def _transport_retry_delay(
        self, method: str, error: httpx.TransportError, attempt: int
    ) -> float | None:
        """Seconds to wait before retrying a transport failure, or None to raise."""
        if attempt >= self.max_retries or not should_retry_transport_error(method, error):
            return None
        return compute_backoff(attempt)

    def _log_request(self, spec: RequestSpec) -> None:
        logger.debug("request: %s %s", spec.method, self._url(spec.path))

    def _log_response(self, spec: RequestSpec, response: httpx.Response) -> None:
        try:
            elapsed = f"{response.elapsed.total_seconds():.3f}s"
        except RuntimeError:
            elapsed = "streaming"
        logger.debug(
            "response: %s %s -> %d (%s)",
            spec.method,
            self._url(spec.path),
            response.status_code,
            elapsed,
        )

    def _log_retry(self, spec: RequestSpec, reason: str, attempt: int, delay: float) -> None:
        logger.warning(
            "retrying %s %s after %s (attempt %d of %d, sleeping %.2fs)",
            spec.method,
            self._url(spec.path),
            reason,
            attempt + 1,
            self.max_retries,
            delay,
        )

    @staticmethod
    def _extract(spec: RequestSpec, response: httpx.Response) -> Any:
        if spec.expects == "none":
            return None
        if spec.expects == "bytes":
            return response.content
        # The API returns dynamic per-form JSON, so the payload type is the caller's
        # to narrow; cast keeps the deliberate Any localized to this one expression.
        return cast(Any, response.json())
