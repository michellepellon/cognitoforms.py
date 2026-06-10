# ABOUTME: Integration tests for iter_document/iter_file streaming downloads on both
# ABOUTME: clients: chunking, error mapping, retries, and response cleanup.

import httpx
import pytest
import pytest_asyncio

from cognitoforms import AsyncCognitoFormsClient, CognitoFormsClient, NotFoundError

from .conftest import BASE

PAYLOAD = b"%PDF-1.7" + bytes(range(256)) * 64  # 16 KiB+ of binary content


@pytest.fixture
def client(sleeps):
    c = CognitoFormsClient(api_key="test-key")
    c._sleep = sleeps.append
    yield c
    c.close()


@pytest_asyncio.fixture
async def async_client(sleeps):
    c = AsyncCognitoFormsClient(api_key="test-key")

    async def record_sleep(delay):
        sleeps.append(delay)

    c._sleep = record_sleep
    yield c
    await c.close()


class TestSyncStreaming:
    def test_iter_document_chunks_concatenate_to_payload(self, client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/entries/42/documents/tpl-1").respond(
            content=PAYLOAD, content_type="application/pdf"
        )
        chunks = list(client.iter_document("f1", "42", "tpl-1", chunk_size=1024))
        assert len(chunks) > 1
        assert all(len(chunk) <= 1024 for chunk in chunks)
        assert b"".join(chunks) == PAYLOAD

    def test_iter_file_chunks_concatenate_to_payload(self, client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/entries/42/files/file-1").respond(content=PAYLOAD)
        chunks = list(client.iter_file("f1", "42", "file-1", chunk_size=4096))
        assert b"".join(chunks) == PAYLOAD

    def test_error_status_raises_mapped_exception(self, client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/entries/42/documents/tpl-1").respond(
            404, json={"Message": "No such document"}
        )
        with pytest.raises(NotFoundError) as exc_info:
            list(client.iter_document("f1", "42", "tpl-1"))
        assert exc_info.value.message == "No such document"

    def test_retry_then_stream(self, client, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms/f1/entries/42/files/file-1")
        route.side_effect = [httpx.Response(503), httpx.Response(200, content=PAYLOAD)]
        assert b"".join(client.iter_file("f1", "42", "file-1")) == PAYLOAD
        assert route.call_count == 2
        assert len(sleeps) == 1

    def test_abandoned_iterator_closes_response(self, client, respx_mock):
        route = respx_mock.get(f"{BASE}/forms/f1/entries/42/files/file-1").respond(content=PAYLOAD)
        stream = client.iter_file("f1", "42", "file-1", chunk_size=1024)
        next(stream)
        stream.close()
        assert route.calls.last.response.is_closed


class TestAsyncStreaming:
    @pytest.mark.asyncio
    async def test_iter_document_chunks_concatenate_to_payload(self, async_client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/entries/42/documents/tpl-1").respond(
            content=PAYLOAD, content_type="application/pdf"
        )
        chunks = [
            chunk
            async for chunk in async_client.iter_document("f1", "42", "tpl-1", chunk_size=1024)
        ]
        assert len(chunks) > 1
        assert b"".join(chunks) == PAYLOAD

    @pytest.mark.asyncio
    async def test_iter_file_chunks_concatenate_to_payload(self, async_client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/entries/42/files/file-1").respond(content=PAYLOAD)
        chunks = [chunk async for chunk in async_client.iter_file("f1", "42", "file-1")]
        assert b"".join(chunks) == PAYLOAD

    @pytest.mark.asyncio
    async def test_error_status_raises_mapped_exception(self, async_client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/entries/42/documents/tpl-1").respond(
            404, json={"Message": "No such document"}
        )
        with pytest.raises(NotFoundError) as exc_info:
            async for _ in async_client.iter_document("f1", "42", "tpl-1"):
                pass
        assert exc_info.value.message == "No such document"

    @pytest.mark.asyncio
    async def test_retry_then_stream(self, async_client, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms/f1/entries/42/files/file-1")
        route.side_effect = [httpx.Response(503), httpx.Response(200, content=PAYLOAD)]
        chunks = [chunk async for chunk in async_client.iter_file("f1", "42", "file-1")]
        assert b"".join(chunks) == PAYLOAD
        assert route.call_count == 2
        assert len(sleeps) == 1

    @pytest.mark.asyncio
    async def test_abandoned_iterator_closes_response(self, async_client, respx_mock):
        route = respx_mock.get(f"{BASE}/forms/f1/entries/42/files/file-1").respond(content=PAYLOAD)
        stream = async_client.iter_file("f1", "42", "file-1", chunk_size=1024)
        await stream.__anext__()
        await stream.aclose()
        assert route.calls.last.response.is_closed
