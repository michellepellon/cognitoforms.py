# ABOUTME: Integration tests for the "cognitoforms" logger: debug request/response
# ABOUTME: lines, retry warnings, and the guarantee that the API key is never logged.

import logging

import httpx
import pytest

from cognitoforms import AsyncCognitoFormsClient, CognitoFormsClient

from .conftest import BASE


@pytest.fixture
def client(sleeps):
    c = CognitoFormsClient(api_key="test-key")
    c._sleep = sleeps.append
    yield c
    c.close()


class TestSyncLogging:
    def test_debug_logs_request_and_response(self, client, respx_mock, caplog):
        respx_mock.get(f"{BASE}/forms").respond(json=[])
        with caplog.at_level(logging.DEBUG, logger="cognitoforms"):
            client.list_forms()
        messages = [r.getMessage() for r in caplog.records]
        assert any("GET" in m and f"{BASE}/forms" in m for m in messages)
        assert any("200" in m for m in messages)

    def test_warning_logged_on_status_retry(self, client, respx_mock, caplog):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = [
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json=[]),
        ]
        with caplog.at_level(logging.WARNING, logger="cognitoforms"):
            client.list_forms()
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        message = warnings[0].getMessage()
        assert "429" in message
        assert "attempt 1" in message

    def test_warning_logged_on_transport_retry(self, client, respx_mock, caplog):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = [httpx.ConnectError("refused"), httpx.Response(200, json=[])]
        with caplog.at_level(logging.WARNING, logger="cognitoforms"):
            client.list_forms()
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "ConnectError" in warnings[0].getMessage()

    def test_api_key_never_logged(self, client, respx_mock, caplog):
        route = respx_mock.post(f"{BASE}/forms/f1/entries")
        route.side_effect = [
            httpx.Response(429, headers={"Retry-After": "0"}),
            httpx.Response(200, json={"Id": "f1-1"}),
        ]
        with caplog.at_level(logging.DEBUG, logger="cognitoforms"):
            client.create_entry("f1", {"Name": "Ada"})
        assert caplog.records
        for record in caplog.records:
            assert "test-key" not in record.getMessage()

    def test_request_body_never_logged(self, client, respx_mock, caplog):
        respx_mock.post(f"{BASE}/forms/f1/entries").respond(json={"Id": "f1-1"})
        with caplog.at_level(logging.DEBUG, logger="cognitoforms"):
            client.create_entry("f1", {"Name": "Ada", "SSN": "000-00-0000"})
        for record in caplog.records:
            assert "Ada" not in record.getMessage()
            assert "000-00-0000" not in record.getMessage()


class TestAsyncLogging:
    @pytest.mark.asyncio
    async def test_warning_logged_on_retry_and_key_never_logged(self, respx_mock, caplog, sleeps):
        route = respx_mock.get(f"{BASE}/forms")
        route.side_effect = [
            httpx.Response(429, headers={"Retry-After": "1"}),
            httpx.Response(200, json=[]),
        ]

        async def record_sleep(delay):
            sleeps.append(delay)

        async with AsyncCognitoFormsClient(api_key="test-key") as client:
            client._sleep = record_sleep
            with caplog.at_level(logging.DEBUG, logger="cognitoforms"):
                await client.list_forms()
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING]
        assert len(warnings) == 1
        assert "429" in warnings[0].getMessage()
        for record in caplog.records:
            assert "test-key" not in record.getMessage()
