# ABOUTME: Sync (CognitoFormsClient) and async (AsyncCognitoFormsClient) clients for
# ABOUTME: the Cognito Forms REST API, with automatic retries on 429 and gateway errors.

from __future__ import annotations

import asyncio
import time
from collections.abc import AsyncIterator, Iterator, Sequence
from datetime import datetime
from typing import IO, Any, cast

import httpx

from ._base import (
    DEFAULT_BASE_URL,
    BaseClient,
    RequestSpec,
    connection_error,
    odata_page,
    same_origin,
)
from .exceptions import CognitoFormsError, error_from_response


class CognitoFormsClient(BaseClient):
    """Synchronous client for the Cognito Forms API.

    Usable as a context manager or directly with an explicit close().
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        max_retries: int = 3,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        super().__init__(api_key, base_url=base_url, timeout=timeout, max_retries=max_retries)
        self._client = httpx.Client(
            base_url=base_url,
            timeout=timeout,
            headers=self._default_headers(),
            transport=transport,
        )
        self._sleep = time.sleep

    def __enter__(self) -> CognitoFormsClient:
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        self._client.close()

    def _request(self, spec: RequestSpec) -> Any:
        attempt = 0
        while True:
            self._log_request(spec)
            try:
                response = self._client.request(
                    spec.method,
                    spec.path,
                    params=spec.params,
                    json=spec.json,
                    files=spec.files,
                    data=spec.data,
                    headers=spec.headers or None,
                )
            except httpx.TransportError as err:
                delay = self._transport_retry_delay(spec.method, err, attempt)
                if delay is None:
                    raise connection_error(spec.method, self._url(spec.path), err) from err
                reason = type(err).__name__
            else:
                self._log_response(spec, response)
                if response.is_success:
                    return self._extract(spec, response)
                delay = self._retry_delay(
                    spec.method, response.status_code, response.headers.get("Retry-After"), attempt
                )
                if delay is None:
                    raise error_from_response(response)
                reason = f"HTTP {response.status_code}"
            self._log_retry(spec, reason, attempt, delay)
            self._sleep(delay)
            attempt += 1

    def list_forms(self) -> list[dict[str, Any]]:
        """List the forms accessible to the API key."""
        spec = self._spec_list_forms()
        return cast(list[dict[str, Any]], self._request(spec))

    def get_form_schema(
        self, form_id: str, *, for_input: bool = False, include_links: bool = False
    ) -> dict[str, Any]:
        """Get the field schema for a form."""
        spec = self._spec_get_form_schema(form_id, for_input=for_input, include_links=include_links)
        return cast(dict[str, Any], self._request(spec))

    def create_entry(self, form_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        """Create an entry; returns the created entry."""
        spec = self._spec_create_entry(form_id, entry)
        return cast(dict[str, Any], self._request(spec))

    def get_entry(self, form_id: str, entry_id: str) -> dict[str, Any]:
        """Retrieve a single entry."""
        spec = self._spec_get_entry(form_id, entry_id)
        return cast(dict[str, Any], self._request(spec))

    def update_entry(self, form_id: str, entry_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        """Partially update an entry; returns the updated entry."""
        spec = self._spec_update_entry(form_id, entry_id, entry)
        return cast(dict[str, Any], self._request(spec))

    def delete_entry(self, form_id: str, entry_id: str) -> None:
        """Delete an entry."""
        self._request(self._spec_delete_entry(form_id, entry_id))

    def list_view_entries(
        self, form_id: str, view_id: str, *, select: str | Sequence[str] | None = None
    ) -> list[dict[str, Any]]:
        """List every row of a saved entry view via the OData endpoint.

        Rows are the view's flattened columns (section fields appear as
        "Section_Field" keys), not full entries; call get_entry(form_id,
        str(row["Id"])) for the full nested entry. The server ignores
        $top/$skip/$filter/$orderby and always returns the whole view, so large
        views can take a minute or more -- raise the constructor timeout if
        needed. A nextLink, if the server ever emits one, is followed
        automatically.
        """
        spec = self._spec_list_view_entries(form_id, view_id, select=select)
        rows, next_link = odata_page(self._request(spec))
        seen: set[str] = set()
        while next_link is not None:
            if next_link in seen:
                raise CognitoFormsError(f"OData nextLink did not advance: {next_link}")
            if not same_origin(next_link, self.base_url):
                raise CognitoFormsError(
                    f"OData nextLink is off-origin and will not be followed: {next_link}"
                )
            seen.add(next_link)
            page, next_link = odata_page(self._request(self._spec_absolute_url(next_link)))
            rows.extend(page)
        return rows

    def count_view_entries(self, form_id: str, view_id: str) -> int:
        """Count the rows in a saved entry view using OData $count.

        Sends $count=true with $select=Id and returns @odata.count, falling back
        to the number of returned rows if the annotation is absent. Counting
        still scans the whole view server-side, so large views can be slow --
        raise the constructor timeout if needed.
        """
        spec = self._spec_list_view_entries(form_id, view_id, select="Id", count=True)
        payload = self._request(spec)
        rows, _ = odata_page(payload)
        count = payload.get("@odata.count")
        return count if isinstance(count, int) else len(rows)

    def import_entries(
        self,
        form_id: str,
        file: bytes | IO[bytes],
        filename: str,
        *,
        import_mode: str,
        email: str | None = None,
    ) -> dict[str, Any]:
        """Import entries from an .xlsx or .csv file; returns import metadata."""
        spec = self._spec_import_entries(
            form_id, file, filename, import_mode=import_mode, email=email
        )
        return cast(dict[str, Any], self._request(spec))

    def get_import_status(self, form_id: str, import_id: str) -> dict[str, Any]:
        """Get the status of an entry import."""
        spec = self._spec_get_import_status(form_id, import_id)
        return cast(dict[str, Any], self._request(spec))

    def _stream_request(self, spec: RequestSpec, *, chunk_size: int) -> Iterator[bytes]:
        """Stream a response body in chunks, with the same retry policy as _request.

        The response is closed on every path (success, error, and early consumer
        abandonment) by the context manager around each attempt.
        """
        attempt = 0
        while True:
            self._log_request(spec)
            with self._client.stream(
                spec.method, spec.path, params=spec.params, headers=spec.headers or None
            ) as response:
                self._log_response(spec, response)
                if response.is_success:
                    yield from response.iter_bytes(chunk_size)
                    return
                response.read()
                delay = self._retry_delay(
                    spec.method, response.status_code, response.headers.get("Retry-After"), attempt
                )
                if delay is None:
                    raise error_from_response(response)
                reason = f"HTTP {response.status_code}"
            self._log_retry(spec, reason, attempt, delay)
            self._sleep(delay)
            attempt += 1

    def get_document(self, form_id: str, entry_id: str, template_id: str) -> bytes:
        """Download a generated entry document as bytes."""
        spec = self._spec_get_document(form_id, entry_id, template_id)
        return cast(bytes, self._request(spec))

    def iter_document(
        self, form_id: str, entry_id: str, template_id: str, *, chunk_size: int = 65536
    ) -> Iterator[bytes]:
        """Stream a generated entry document in chunks without buffering it in memory."""
        return self._stream_request(
            self._spec_get_document(form_id, entry_id, template_id), chunk_size=chunk_size
        )

    def upload_file(
        self, file: bytes | IO[bytes], filename: str, content_type: str | None = None
    ) -> dict[str, Any]:
        """Upload a file; returns a reference whose Id can be attached to entries."""
        spec = self._spec_upload_file(file, filename, content_type)
        return cast(dict[str, Any], self._request(spec))

    def get_file(self, form_id: str, entry_id: str, file_id: str) -> bytes:
        """Download a file attached to an entry as bytes."""
        spec = self._spec_get_file(form_id, entry_id, file_id)
        return cast(bytes, self._request(spec))

    def iter_file(
        self, form_id: str, entry_id: str, file_id: str, *, chunk_size: int = 65536
    ) -> Iterator[bytes]:
        """Stream a file attached to an entry in chunks without buffering it in memory."""
        return self._stream_request(
            self._spec_get_file(form_id, entry_id, file_id), chunk_size=chunk_size
        )

    def set_public_link_availability(
        self,
        form_id: str,
        *,
        start: datetime | str | None = None,
        end: datetime | str | None = None,
        message: str | None = None,
    ) -> dict[str, Any]:
        """Set a form's public link availability window and not-available message."""
        spec = self._spec_set_public_link_availability(
            form_id, start=start, end=end, message=message
        )
        return cast(dict[str, Any], self._request(spec))


class AsyncCognitoFormsClient(BaseClient):
    """Asynchronous client for the Cognito Forms API.

    Usable as an async context manager or directly with an explicit close().
    """

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        max_retries: int = 3,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(api_key, base_url=base_url, timeout=timeout, max_retries=max_retries)
        self._client = httpx.AsyncClient(
            base_url=base_url,
            timeout=timeout,
            headers=self._default_headers(),
            transport=transport,
        )
        self._sleep = asyncio.sleep

    async def __aenter__(self) -> AsyncCognitoFormsClient:
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        await self.close()

    async def close(self) -> None:
        """Close the underlying HTTP connection pool."""
        await self._client.aclose()

    async def _request(self, spec: RequestSpec) -> Any:
        attempt = 0
        while True:
            self._log_request(spec)
            try:
                response = await self._client.request(
                    spec.method,
                    spec.path,
                    params=spec.params,
                    json=spec.json,
                    files=spec.files,
                    data=spec.data,
                    headers=spec.headers or None,
                )
            except httpx.TransportError as err:
                delay = self._transport_retry_delay(spec.method, err, attempt)
                if delay is None:
                    raise connection_error(spec.method, self._url(spec.path), err) from err
                reason = type(err).__name__
            else:
                self._log_response(spec, response)
                if response.is_success:
                    return self._extract(spec, response)
                delay = self._retry_delay(
                    spec.method, response.status_code, response.headers.get("Retry-After"), attempt
                )
                if delay is None:
                    raise error_from_response(response)
                reason = f"HTTP {response.status_code}"
            self._log_retry(spec, reason, attempt, delay)
            await self._sleep(delay)
            attempt += 1

    async def list_forms(self) -> list[dict[str, Any]]:
        """List the forms accessible to the API key."""
        spec = self._spec_list_forms()
        return cast(list[dict[str, Any]], await self._request(spec))

    async def get_form_schema(
        self, form_id: str, *, for_input: bool = False, include_links: bool = False
    ) -> dict[str, Any]:
        """Get the field schema for a form."""
        spec = self._spec_get_form_schema(form_id, for_input=for_input, include_links=include_links)
        return cast(dict[str, Any], await self._request(spec))

    async def create_entry(self, form_id: str, entry: dict[str, Any]) -> dict[str, Any]:
        """Create an entry; returns the created entry."""
        spec = self._spec_create_entry(form_id, entry)
        return cast(dict[str, Any], await self._request(spec))

    async def get_entry(self, form_id: str, entry_id: str) -> dict[str, Any]:
        """Retrieve a single entry."""
        spec = self._spec_get_entry(form_id, entry_id)
        return cast(dict[str, Any], await self._request(spec))

    async def update_entry(
        self, form_id: str, entry_id: str, entry: dict[str, Any]
    ) -> dict[str, Any]:
        """Partially update an entry; returns the updated entry."""
        spec = self._spec_update_entry(form_id, entry_id, entry)
        return cast(dict[str, Any], await self._request(spec))

    async def delete_entry(self, form_id: str, entry_id: str) -> None:
        """Delete an entry."""
        await self._request(self._spec_delete_entry(form_id, entry_id))

    async def list_view_entries(
        self, form_id: str, view_id: str, *, select: str | Sequence[str] | None = None
    ) -> list[dict[str, Any]]:
        """List every row of a saved entry view via the OData endpoint.

        Rows are the view's flattened columns (section fields appear as
        "Section_Field" keys), not full entries; call get_entry(form_id,
        str(row["Id"])) for the full nested entry. The server ignores
        $top/$skip/$filter/$orderby and always returns the whole view, so large
        views can take a minute or more -- raise the constructor timeout if
        needed. A nextLink, if the server ever emits one, is followed
        automatically.
        """
        spec = self._spec_list_view_entries(form_id, view_id, select=select)
        rows, next_link = odata_page(await self._request(spec))
        seen: set[str] = set()
        while next_link is not None:
            if next_link in seen:
                raise CognitoFormsError(f"OData nextLink did not advance: {next_link}")
            if not same_origin(next_link, self.base_url):
                raise CognitoFormsError(
                    f"OData nextLink is off-origin and will not be followed: {next_link}"
                )
            seen.add(next_link)
            page, next_link = odata_page(await self._request(self._spec_absolute_url(next_link)))
            rows.extend(page)
        return rows

    async def count_view_entries(self, form_id: str, view_id: str) -> int:
        """Count the rows in a saved entry view using OData $count.

        Sends $count=true with $select=Id and returns @odata.count, falling back
        to the number of returned rows if the annotation is absent. Counting
        still scans the whole view server-side, so large views can be slow --
        raise the constructor timeout if needed.
        """
        spec = self._spec_list_view_entries(form_id, view_id, select="Id", count=True)
        payload = await self._request(spec)
        rows, _ = odata_page(payload)
        count = payload.get("@odata.count")
        return count if isinstance(count, int) else len(rows)

    async def import_entries(
        self,
        form_id: str,
        file: bytes | IO[bytes],
        filename: str,
        *,
        import_mode: str,
        email: str | None = None,
    ) -> dict[str, Any]:
        """Import entries from an .xlsx or .csv file; returns import metadata."""
        spec = self._spec_import_entries(
            form_id, file, filename, import_mode=import_mode, email=email
        )
        return cast(dict[str, Any], await self._request(spec))

    async def get_import_status(self, form_id: str, import_id: str) -> dict[str, Any]:
        """Get the status of an entry import."""
        spec = self._spec_get_import_status(form_id, import_id)
        return cast(dict[str, Any], await self._request(spec))

    async def _stream_request(self, spec: RequestSpec, *, chunk_size: int) -> AsyncIterator[bytes]:
        """Stream a response body in chunks, with the same retry policy as _request.

        The response is closed on every path (success, error, and early consumer
        abandonment) by the context manager around each attempt.
        """
        attempt = 0
        while True:
            self._log_request(spec)
            async with self._client.stream(
                spec.method, spec.path, params=spec.params, headers=spec.headers or None
            ) as response:
                self._log_response(spec, response)
                if response.is_success:
                    async for chunk in response.aiter_bytes(chunk_size):
                        yield chunk
                    return
                await response.aread()
                delay = self._retry_delay(
                    spec.method, response.status_code, response.headers.get("Retry-After"), attempt
                )
                if delay is None:
                    raise error_from_response(response)
                reason = f"HTTP {response.status_code}"
            self._log_retry(spec, reason, attempt, delay)
            await self._sleep(delay)
            attempt += 1

    async def get_document(self, form_id: str, entry_id: str, template_id: str) -> bytes:
        """Download a generated entry document as bytes."""
        spec = self._spec_get_document(form_id, entry_id, template_id)
        return cast(bytes, await self._request(spec))

    def iter_document(
        self, form_id: str, entry_id: str, template_id: str, *, chunk_size: int = 65536
    ) -> AsyncIterator[bytes]:
        """Stream a generated entry document in chunks without buffering it in memory."""
        return self._stream_request(
            self._spec_get_document(form_id, entry_id, template_id), chunk_size=chunk_size
        )

    async def upload_file(
        self, file: bytes | IO[bytes], filename: str, content_type: str | None = None
    ) -> dict[str, Any]:
        """Upload a file; returns a reference whose Id can be attached to entries."""
        spec = self._spec_upload_file(file, filename, content_type)
        return cast(dict[str, Any], await self._request(spec))

    async def get_file(self, form_id: str, entry_id: str, file_id: str) -> bytes:
        """Download a file attached to an entry as bytes."""
        spec = self._spec_get_file(form_id, entry_id, file_id)
        return cast(bytes, await self._request(spec))

    def iter_file(
        self, form_id: str, entry_id: str, file_id: str, *, chunk_size: int = 65536
    ) -> AsyncIterator[bytes]:
        """Stream a file attached to an entry in chunks without buffering it in memory."""
        return self._stream_request(
            self._spec_get_file(form_id, entry_id, file_id), chunk_size=chunk_size
        )

    async def set_public_link_availability(
        self,
        form_id: str,
        *,
        start: datetime | str | None = None,
        end: datetime | str | None = None,
        message: str | None = None,
    ) -> dict[str, Any]:
        """Set a form's public link availability window and not-available message."""
        spec = self._spec_set_public_link_availability(
            form_id, start=start, end=end, message=message
        )
        return cast(dict[str, Any], await self._request(spec))
