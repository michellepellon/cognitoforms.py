# ABOUTME: Unit tests for datetime serialization used by set_public_link_availability
# ABOUTME: and percent-encoding of ids used in URL path segments.

from datetime import UTC, datetime

from cognitoforms._base import EndpointSpecs, encode_path_segment, isoformat_param


class TestIsoformatParam:
    def test_naive_datetime(self):
        assert isoformat_param(datetime(2026, 6, 1, 9, 30, 0)) == "2026-06-01T09:30:00"

    def test_aware_datetime(self):
        value = datetime(2026, 6, 1, 9, 30, 0, tzinfo=UTC)
        assert isoformat_param(value) == "2026-06-01T09:30:00+00:00"

    def test_string_passes_through(self):
        assert isoformat_param("2026-06-01T09:30:00Z") == "2026-06-01T09:30:00Z"

    def test_none_passes_through(self):
        assert isoformat_param(None) is None


class TestAvailabilityBody:
    def test_datetimes_serialized_and_none_fields_omitted(self):
        spec = EndpointSpecs()._spec_set_public_link_availability(
            "form-1",
            start=datetime(2026, 6, 1, tzinfo=UTC),
            end=None,
            message=None,
        )
        assert spec.json == {"Start": "2026-06-01T00:00:00+00:00"}

    def test_all_fields(self):
        spec = EndpointSpecs()._spec_set_public_link_availability(
            "form-1",
            start="2026-06-01T00:00:00Z",
            end="2026-06-30T00:00:00Z",
            message="Closed for the season",
        )
        assert spec.json == {
            "Start": "2026-06-01T00:00:00Z",
            "End": "2026-06-30T00:00:00Z",
            "Message": "Closed for the season",
        }


class TestPathEncoding:
    def test_plain_id_unchanged(self):
        assert encode_path_segment("abc123") == "abc123"

    def test_space_encoded(self):
        assert encode_path_segment("a b") == "a%20b"

    def test_slash_encoded(self):
        assert encode_path_segment("a/b") == "a%2Fb"

    def test_unicode_encoded(self):
        assert encode_path_segment("café") == "caf%C3%A9"

    def test_entry_path_uses_encoded_segments(self):
        spec = EndpointSpecs()._spec_get_entry("f 1", "e/2")
        assert spec.path == "/forms/f%201/entries/e%2F2"
