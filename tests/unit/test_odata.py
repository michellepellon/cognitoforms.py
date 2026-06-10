# ABOUTME: Unit tests for the OData helpers: query param construction ($select/$count),
# ABOUTME: page extraction (value list + nextLink), and the view-entries request spec.

import pytest

from cognitoforms import CognitoFormsError
from cognitoforms._base import EndpointSpecs, odata_page, odata_query, same_origin


class TestOdataQuery:
    def test_string_select_passes_through(self):
        assert odata_query("Id,Entry_Status", count=False) == {"$select": "Id,Entry_Status"}

    def test_sequence_select_is_comma_joined(self):
        assert odata_query(["Id", "Entry_Status"], count=False) == {"$select": "Id,Entry_Status"}

    def test_single_item_sequence(self):
        assert odata_query(["Id"], count=False) == {"$select": "Id"}

    def test_none_select_omits_param(self):
        assert odata_query(None, count=False) == {}

    def test_count_flag_emits_count_param(self):
        assert odata_query(None, count=True) == {"$count": "true"}

    def test_select_and_count_together(self):
        assert odata_query("Id", count=True) == {"$select": "Id", "$count": "true"}


class TestOdataPage:
    def test_extracts_value_list(self):
        rows, next_link = odata_page({"@odata.context": "ctx", "value": [{"Id": 1}, {"Id": 2}]})
        assert rows == [{"Id": 1}, {"Id": 2}]
        assert next_link is None

    def test_extracts_next_link(self):
        rows, next_link = odata_page(
            {"value": [{"Id": 1}], "@odata.nextLink": "https://example.com/next"}
        )
        assert rows == [{"Id": 1}]
        assert next_link == "https://example.com/next"

    def test_non_string_next_link_is_none(self):
        rows, next_link = odata_page({"value": [], "@odata.nextLink": 7})
        assert rows == []
        assert next_link is None

    def test_missing_value_raises(self):
        with pytest.raises(CognitoFormsError):
            odata_page({"@odata.context": "ctx"})

    def test_non_list_value_raises(self):
        with pytest.raises(CognitoFormsError):
            odata_page({"value": "not-a-list"})

    def test_non_dict_payload_raises(self):
        with pytest.raises(CognitoFormsError):
            odata_page([{"Id": 1}])


class TestViewEntriesSpec:
    def test_path_and_method(self):
        spec = EndpointSpecs()._spec_list_view_entries("541", "2")
        assert spec.method == "GET"
        assert spec.path == "/odata/Forms(541)/Views(2)/Entries"
        assert spec.params is None

    def test_select_and_count_params(self):
        spec = EndpointSpecs()._spec_list_view_entries("541", "2", select=["Id"], count=True)
        assert spec.params == {"$select": "Id", "$count": "true"}

    def test_ids_are_path_encoded(self):
        spec = EndpointSpecs()._spec_list_view_entries("a/b", "c d")
        assert spec.path == "/odata/Forms(a%2Fb)/Views(c%20d)/Entries"

    def test_absolute_url_spec(self):
        spec = EndpointSpecs()._spec_absolute_url("https://example.com/odata/next?page=2")
        assert spec.method == "GET"
        assert spec.path == "https://example.com/odata/next?page=2"


class TestSameOrigin:
    def test_same_scheme_and_host(self):
        assert same_origin(
            "https://www.cognitoforms.com/api/odata/next", "https://www.cognitoforms.com/api"
        )

    def test_different_host_rejected(self):
        assert not same_origin(
            "https://evil.example.com/api/odata", "https://www.cognitoforms.com/api"
        )

    def test_different_scheme_rejected(self):
        assert not same_origin(
            "http://www.cognitoforms.com/api", "https://www.cognitoforms.com/api"
        )

    def test_different_port_rejected(self):
        assert not same_origin(
            "https://www.cognitoforms.com:8443/api", "https://www.cognitoforms.com/api"
        )
