# ABOUTME: End-to-end tests for the OData view-entries methods against the real API.
# ABOUTME: Assertions check key presence only and never echo row values (real form data).

import os

import pytest

from cognitoforms import CognitoFormsClient

_REQUIRED = ("COGNITOFORMS_API_KEY", "COGNITOFORMS_TEST_FORM_ID", "COGNITOFORMS_TEST_VIEW_ID")

pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not all(os.environ.get(name) for name in _REQUIRED),
        reason="e2e view tests require COGNITOFORMS_API_KEY, COGNITOFORMS_TEST_FORM_ID, "
        "and COGNITOFORMS_TEST_VIEW_ID",
    ),
]


@pytest.fixture
def client():
    # Large views are slow server-side; allow well beyond the default 30s.
    with CognitoFormsClient(timeout=300.0) as c:
        yield c


@pytest.fixture
def form_id():
    return os.environ["COGNITOFORMS_TEST_FORM_ID"]


@pytest.fixture
def view_id():
    return os.environ["COGNITOFORMS_TEST_VIEW_ID"]


def test_list_view_entries_and_get_entry(client, form_id, view_id):
    rows = client.list_view_entries(form_id, view_id)
    assert len(rows) > 0
    # Pre-compute booleans so a failure never prints row contents.
    every_row_is_a_dict = all(isinstance(row, dict) for row in rows)
    assert every_row_is_a_dict
    every_row_has_an_id = all("Id" in row for row in rows)
    assert every_row_has_an_id
    entry = client.get_entry(form_id, str(rows[0]["Id"]))
    entry_is_dict_with_id = isinstance(entry, dict) and "Id" in entry
    assert entry_is_dict_with_id


def test_count_matches_listing(client, form_id, view_id):
    rows = client.list_view_entries(form_id, view_id, select="Id")
    count = client.count_view_entries(form_id, view_id)
    assert count == len(rows)
    assert count > 0
