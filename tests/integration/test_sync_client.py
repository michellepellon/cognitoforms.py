# ABOUTME: Integration tests for CognitoFormsClient against a respx-mocked transport:
# ABOUTME: request construction, response parsing, error mapping, and retry behavior.

import io
from datetime import UTC, datetime

import httpx
import pytest

from cognitoforms import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    CognitoFormsClient,
    ConflictError,
    NotFoundError,
    PermissionDeniedError,
    RateLimitError,
    ServerError,
)

from .conftest import BASE, assert_body_contains


@pytest.fixture
def client(sleeps):
    c = CognitoFormsClient(api_key="test-key")
    c._sleep = sleeps.append
    yield c
    c.close()


class TestRequests:
    def test_list_forms(self, client, respx_mock):
        route = respx_mock.get(f"{BASE}/forms").respond(json=[{"Id": "1", "Name": "Contact"}])
        forms = client.list_forms()
        assert forms == [{"Id": "1", "Name": "Contact"}]
        request = route.calls.last.request
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.headers["User-Agent"].startswith("cognitoforms-python/")

    def test_get_form_schema_defaults_send_no_query(self, client, respx_mock):
        route = respx_mock.get(f"{BASE}/forms/f1/schema").respond(json={"type": "object"})
        schema = client.get_form_schema("f1")
        assert schema == {"type": "object"}
        assert route.calls.last.request.url.query == b""

    def test_get_form_schema_flags(self, client, respx_mock):
        route = respx_mock.get(f"{BASE}/forms/f1/schema").respond(json={})
        client.get_form_schema("f1", for_input=True, include_links=True)
        query = route.calls.last.request.url.query
        assert b"input=true" in query
        assert b"includeLinks=true" in query

    def test_create_entry(self, client, respx_mock):
        route = respx_mock.post(f"{BASE}/forms/f1/entries").respond(
            json={"Id": "f1-7", "Name": "Ada"}
        )
        entry = {"Name": "Ada", "Entry": {"Action": "Submit", "Role": "Public"}}
        created = client.create_entry("f1", entry)
        assert created == {"Id": "f1-7", "Name": "Ada"}
        request = route.calls.last.request
        assert request.headers["Content-Type"] == "application/json"
        assert_body_contains(request, b'"Name":"Ada"', b'"Action":"Submit"')

    def test_get_entry(self, client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/entries/42").respond(json={"Id": "f1-42"})
        assert client.get_entry("f1", "42") == {"Id": "f1-42"}

    def test_update_entry(self, client, respx_mock):
        route = respx_mock.patch(f"{BASE}/forms/f1/entries/42").respond(
            json={"Id": "f1-42", "Name": "Grace"}
        )
        updated = client.update_entry("f1", "42", {"Name": "Grace"})
        assert updated == {"Id": "f1-42", "Name": "Grace"}
        assert_body_contains(route.calls.last.request, b'"Name":"Grace"')

    def test_delete_entry_returns_none_on_204(self, client, respx_mock):
        respx_mock.delete(f"{BASE}/forms/f1/entries/42").respond(204)
        assert client.delete_entry("f1", "42") is None

    def test_ids_are_path_encoded(self, client, respx_mock):
        route = respx_mock.get(f"{BASE}/forms/f%201/entries/e%2F2").respond(json={})
        client.get_entry("f 1", "e/2")
        assert route.calls.last.request.url.raw_path.endswith(b"/forms/f%201/entries/e%2F2")

    def test_import_entries_multipart(self, client, respx_mock):
        route = respx_mock.post(f"{BASE}/forms/f1/import-entries").respond(
            json={"ImportId": "imp-1"}
        )
        result = client.import_entries(
            "f1",
            b"col1,col2\na,b\n",
            "data.csv",
            import_mode="CreateNew",
            email="ops@example.com",
        )
        assert result == {"ImportId": "imp-1"}
        request = route.calls.last.request
        assert request.headers["Content-Type"].startswith("multipart/form-data")
        assert_body_contains(
            request,
            b'name="File"; filename="data.csv"',
            b"col1,col2\na,b\n",
            b'name="ImportMode"',
            b"CreateNew",
            b'name="Email"',
            b"ops@example.com",
        )

    def test_import_entries_omits_email_and_accepts_io(self, client, respx_mock):
        route = respx_mock.post(f"{BASE}/forms/f1/import-entries").respond(json={})
        client.import_entries(
            "f1", io.BytesIO(b"col1\nv\n"), "data.csv", import_mode="UpdateExisting"
        )
        body = route.calls.last.request.read()
        assert b"Email" not in body
        assert b"UpdateExisting" in body
        assert b"col1\nv\n" in body

    def test_get_import_status(self, client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/import-status/imp-1").respond(
            json={"Status": "Completed", "Succeeded": 10, "Failed": 0}
        )
        status = client.get_import_status("f1", "imp-1")
        assert status["Status"] == "Completed"

    def test_get_document_returns_exact_bytes(self, client, respx_mock):
        payload = b"%PDF-1.7\x00\x01binary"
        respx_mock.get(f"{BASE}/forms/f1/entries/42/documents/tpl-1").respond(
            content=payload, content_type="application/pdf"
        )
        assert client.get_document("f1", "42", "tpl-1") == payload

    def test_upload_file_multipart_with_content_type(self, client, respx_mock):
        route = respx_mock.post(f"{BASE}/files").respond(json={"Id": "file-1"})
        result = client.upload_file(b"\x89PNG\r\n", "logo.png", content_type="image/png")
        assert result == {"Id": "file-1"}
        assert_body_contains(
            route.calls.last.request,
            b'name="File"; filename="logo.png"',
            b"Content-Type: image/png",
            b"\x89PNG\r\n",
        )

    def test_upload_file_accepts_io_without_content_type(self, client, respx_mock):
        route = respx_mock.post(f"{BASE}/files").respond(json={"Id": "file-2"})
        client.upload_file(io.BytesIO(b"file-bytes"), "notes.txt")
        assert_body_contains(
            route.calls.last.request, b'name="File"; filename="notes.txt"', b"file-bytes"
        )

    def test_get_file_returns_exact_bytes(self, client, respx_mock):
        payload = b"\x00\x01\x02attachment"
        respx_mock.get(f"{BASE}/forms/f1/entries/42/files/file-1").respond(content=payload)
        assert client.get_file("f1", "42", "file-1") == payload

    def test_set_public_link_availability_serializes_datetimes(self, client, respx_mock):
        route = respx_mock.post(f"{BASE}/forms/f1/public-link-availability").respond(
            json={"Start": "2026-06-01T00:00:00+00:00"}
        )
        result = client.set_public_link_availability(
            "f1",
            start=datetime(2026, 6, 1, tzinfo=UTC),
            message="Closed",
        )
        assert result == {"Start": "2026-06-01T00:00:00+00:00"}
        body = route.calls.last.request.read()
        assert b'"Start":"2026-06-01T00:00:00+00:00"' in body
        assert b'"Message":"Closed"' in body
        assert b"End" not in body


class TestErrorMapping:
    def test_400_bad_request(self, client, respx_mock):
        respx_mock.post(f"{BASE}/forms/f1/entries").respond(
            400,
            json={"Message": "Invalid entry", "Type": "Validation", "SupportCode": "SUP-9"},
        )
        with pytest.raises(BadRequestError) as exc_info:
            client.create_entry("f1", {"Name": 1})
        assert exc_info.value.message == "Invalid entry"
        assert exc_info.value.support_code == "SUP-9"

    def test_401_authentication(self, client, respx_mock):
        respx_mock.get(f"{BASE}/forms").respond(401, json={"Message": "Invalid key"})
        with pytest.raises(AuthenticationError):
            client.list_forms()

    def test_403_permission_denied(self, client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/schema").respond(403, json={"Message": "No scope"})
        with pytest.raises(PermissionDeniedError):
            client.get_form_schema("f1")

    def test_404_not_found(self, client, respx_mock):
        respx_mock.get(f"{BASE}/forms/f1/entries/42").respond(404)
        with pytest.raises(NotFoundError):
            client.get_entry("f1", "42")

    def test_409_conflict(self, client, respx_mock):
        respx_mock.patch(f"{BASE}/forms/f1/entries/42").respond(
            409, json={"Message": "Entry changed"}
        )
        with pytest.raises(ConflictError):
            client.update_entry("f1", "42", {"Name": "x"})

    def test_429_rate_limit_raises_when_retries_disabled(self, respx_mock):
        respx_mock.get(f"{BASE}/forms").respond(
            429, json={"Message": "Too many"}, headers={"Retry-After": "9"}
        )
        with (
            CognitoFormsClient(api_key="test-key", max_retries=0) as client,
            pytest.raises(RateLimitError) as exc_info,
        ):
            client.list_forms()
        assert exc_info.value.retry_after == 9.0

    def test_500_server_error_not_retried(self, client, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms").respond(500, json={"Message": "Boom"})
        with pytest.raises(ServerError):
            client.list_forms()
        assert route.call_count == 1
        assert sleeps == []


class TestRetries:
    def test_429_retry_then_succeed_honors_retry_after(self, client, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = [
            httpx.Response(429, headers={"Retry-After": "3"}),
            httpx.Response(200, json=[{"Id": "1"}]),
        ]
        assert client.list_forms() == [{"Id": "1"}]
        assert route.call_count == 2
        assert sleeps == [3.0]

    def test_429_without_retry_after_uses_backoff(self, client, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = [httpx.Response(429), httpx.Response(200, json=[])]
        client.list_forms()
        assert len(sleeps) == 1
        assert 0.25 <= sleeps[0] <= 0.5

    def test_429_retried_for_post(self, client, respx_mock, sleeps):
        route = respx_mock.post(f"{BASE}/forms/f1/entries")
        route.side_effect = [
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json={"Id": "f1-1"}),
        ]
        assert client.create_entry("f1", {"Name": "Ada"}) == {"Id": "f1-1"}
        assert route.call_count == 2

    def test_503_retry_then_succeed_on_get(self, client, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = [httpx.Response(503), httpx.Response(200, json=[])]
        assert client.list_forms() == []
        assert route.call_count == 2
        assert len(sleeps) == 1

    def test_503_not_retried_on_post(self, client, respx_mock, sleeps):
        route = respx_mock.post(f"{BASE}/forms/f1/entries").respond(503)
        with pytest.raises(ServerError):
            client.create_entry("f1", {"Name": "Ada"})
        assert route.call_count == 1
        assert sleeps == []

    def test_retry_exhausted_raises(self, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms").respond(
            429, headers={"Retry-After": "1"}, json={"Message": "Too many"}
        )
        with CognitoFormsClient(api_key="test-key", max_retries=2) as client:
            client._sleep = sleeps.append
            with pytest.raises(RateLimitError):
                client.list_forms()
        assert route.call_count == 3
        assert sleeps == [1.0, 1.0]


class TestTransportErrors:
    def test_connect_error_then_success_retries(self, client, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = [httpx.ConnectError("refused"), httpx.Response(200, json=[])]
        assert client.list_forms() == []
        assert route.call_count == 2
        assert len(sleeps) == 1

    def test_connect_error_exhaustion_raises_connection_error(self, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = httpx.ConnectError("refused")
        with CognitoFormsClient(api_key="test-key", max_retries=2) as client:
            client._sleep = sleeps.append
            with pytest.raises(APIConnectionError) as exc_info:
                client.list_forms()
        assert route.call_count == 3
        assert isinstance(exc_info.value.__cause__, httpx.ConnectError)
        assert "GET" in str(exc_info.value)
        assert "/forms" in str(exc_info.value)

    def test_read_timeout_on_post_not_retried(self, client, respx_mock, sleeps):
        route = respx_mock.post(f"{BASE}/forms/f1/entries")
        route.side_effect = httpx.ReadTimeout("timed out")
        with pytest.raises(APIConnectionError) as exc_info:
            client.create_entry("f1", {"Name": "Ada"})
        assert route.call_count == 1
        assert sleeps == []
        assert isinstance(exc_info.value.__cause__, httpx.ReadTimeout)

    def test_read_timeout_on_get_retried(self, client, respx_mock, sleeps):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = [httpx.ReadTimeout("timed out"), httpx.Response(200, json=[])]
        assert client.list_forms() == []
        assert route.call_count == 2
        assert len(sleeps) == 1
