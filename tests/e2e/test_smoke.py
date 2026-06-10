# ABOUTME: Read-only end-to-end smoke tests against the real Cognito Forms API.
# ABOUTME: Skipped unless COGNITOFORMS_API_KEY is set; run with: uv run pytest -m e2e

import os

import pytest

from cognitoforms import CognitoFormsClient

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not os.environ.get("COGNITOFORMS_API_KEY"),
        reason="COGNITOFORMS_API_KEY is not set; e2e tests require a real API key",
    ),
]


@pytest.fixture
def client():
    with CognitoFormsClient() as c:
        yield c


def test_list_forms(client):
    forms = client.list_forms()
    assert isinstance(forms, list)
    for form in forms:
        assert "Id" in form


def test_get_form_schema(client):
    form_id = os.environ.get("COGNITOFORMS_TEST_FORM_ID")
    if not form_id:
        forms = client.list_forms()
        if not forms:
            pytest.skip("No forms available and COGNITOFORMS_TEST_FORM_ID is not set")
        form_id = forms[0]["Id"]
    schema = client.get_form_schema(form_id)
    assert isinstance(schema, dict)
    assert schema
