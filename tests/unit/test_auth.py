# ABOUTME: Unit tests for API key resolution: explicit argument wins over the
# ABOUTME: COGNITOFORMS_API_KEY environment variable, and missing both raises clearly.

import pytest

from cognitoforms import AsyncCognitoFormsClient, CognitoFormsClient
from cognitoforms.exceptions import CognitoFormsError


class TestSyncAuthResolution:
    def test_explicit_key_wins_over_env(self, monkeypatch):
        monkeypatch.setenv("COGNITOFORMS_API_KEY", "env-key")
        with CognitoFormsClient(api_key="arg-key") as client:
            assert client.api_key == "arg-key"

    def test_env_fallback(self, monkeypatch):
        monkeypatch.setenv("COGNITOFORMS_API_KEY", "env-key")
        with CognitoFormsClient() as client:
            assert client.api_key == "env-key"

    def test_missing_key_raises_clear_error(self, monkeypatch):
        monkeypatch.delenv("COGNITOFORMS_API_KEY", raising=False)
        with pytest.raises(CognitoFormsError, match="COGNITOFORMS_API_KEY"):
            CognitoFormsClient()


class TestAsyncAuthResolution:
    def test_explicit_key_wins_over_env(self, monkeypatch):
        monkeypatch.setenv("COGNITOFORMS_API_KEY", "env-key")
        client = AsyncCognitoFormsClient(api_key="arg-key")
        assert client.api_key == "arg-key"

    def test_env_fallback(self, monkeypatch):
        monkeypatch.setenv("COGNITOFORMS_API_KEY", "env-key")
        client = AsyncCognitoFormsClient()
        assert client.api_key == "env-key"

    def test_missing_key_raises_clear_error(self, monkeypatch):
        monkeypatch.delenv("COGNITOFORMS_API_KEY", raising=False)
        with pytest.raises(CognitoFormsError, match="COGNITOFORMS_API_KEY"):
            AsyncCognitoFormsClient()
