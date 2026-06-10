# ABOUTME: Shared fixtures and helpers for integration tests that exercise the
# ABOUTME: clients against respx-mocked transports (no real network I/O).

import pytest

BASE = "https://www.cognitoforms.com/api"


@pytest.fixture
def sleeps():
    """Collects the delays the client would have slept; tests never actually sleep."""
    return []


def assert_body_contains(request, *fragments: bytes):
    """Assert that each byte fragment appears in the raw request body."""
    body = request.read()
    for fragment in fragments:
        assert fragment in body, f"{fragment!r} not found in request body"
