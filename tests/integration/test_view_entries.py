# ABOUTME: Integration tests for the OData view-entries methods against respx-mocked
# ABOUTME: transports: query serialization, nextLink following, error mapping, retries.

import httpx
import pytest
import pytest_asyncio

from cognitoforms import (
    AsyncCognitoFormsClient,
    CognitoFormsClient,
    CognitoFormsError,
    NotFoundError,
)

from .conftest import BASE

VIEW_URL = f"{BASE}/odata/Forms(541)/Views(2)/Entries"


@pytest.fixture
def client(sleeps):
    c = CognitoFormsClient(api_key="test-key")
    c._sleep = sleeps.append
    yield c
    c.close()


@pytest_asyncio.fixture
async def aclient(sleeps):
    c = AsyncCognitoFormsClient(api_key="test-key")

    async def record_sleep(delay):
        sleeps.append(delay)

    c._sleep = record_sleep
    yield c
    await c.close()


class TestListViewEntries:
    def test_single_page(self, client, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(
            json={
                "@odata.context": "ctx",
                "value": [{"Id": 1, "Entry_Status": "Complete"}, {"Id": 2}],
            }
        )
        rows = client.list_view_entries("541", "2")
        assert rows == [{"Id": 1, "Entry_Status": "Complete"}, {"Id": 2}]
        request = route.calls.last.request
        assert request.headers["Authorization"] == "Bearer test-key"
        assert request.url.query == b""

    def test_select_sequence_is_comma_joined(self, client, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(json={"value": []})
        client.list_view_entries("541", "2", select=["Id", "Entry_Status"])
        assert route.calls.last.request.url.params["$select"] == "Id,Entry_Status"

    def test_select_string_passes_through(self, client, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(json={"value": []})
        client.list_view_entries("541", "2", select="Id,Entry_DateSubmitted")
        assert route.calls.last.request.url.params["$select"] == "Id,Entry_DateSubmitted"

    def test_follows_next_link_across_pages(self, client, respx_mock):
        route = respx_mock.get(VIEW_URL)
        route.side_effect = [
            httpx.Response(
                200, json={"value": [{"Id": 1}], "@odata.nextLink": f"{VIEW_URL}?page=2"}
            ),
            httpx.Response(200, json={"value": [{"Id": 2}]}),
        ]
        rows = client.list_view_entries("541", "2")
        assert rows == [{"Id": 1}, {"Id": 2}]
        assert route.call_count == 2
        assert route.calls[1].request.url.params["page"] == "2"

    def test_repeated_next_link_raises(self, client, respx_mock):
        looping = f"{VIEW_URL}?page=2"
        route = respx_mock.get(VIEW_URL)
        route.side_effect = [
            httpx.Response(200, json={"value": [{"Id": 1}], "@odata.nextLink": looping}),
            httpx.Response(200, json={"value": [{"Id": 1}], "@odata.nextLink": looping}),
        ]
        with pytest.raises(CognitoFormsError):
            client.list_view_entries("541", "2")
        assert route.call_count == 2

    def test_missing_value_raises(self, client, respx_mock):
        respx_mock.get(VIEW_URL).respond(json={"@odata.context": "ctx"})
        with pytest.raises(CognitoFormsError):
            client.list_view_entries("541", "2")

    def test_404_raises_not_found(self, client, respx_mock):
        respx_mock.get(VIEW_URL).respond(404)
        with pytest.raises(NotFoundError):
            client.list_view_entries("541", "2")

    def test_429_retried(self, client, respx_mock, sleeps):
        route = respx_mock.get(VIEW_URL)
        route.side_effect = [
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json={"value": [{"Id": 1}]}),
        ]
        assert client.list_view_entries("541", "2") == [{"Id": 1}]
        assert route.call_count == 2
        assert sleeps == [2.0]


class TestCountViewEntries:
    def test_reads_odata_count(self, client, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(json={"@odata.count": 243, "value": [{"Id": 1}]})
        assert client.count_view_entries("541", "2") == 243
        params = route.calls.last.request.url.params
        assert params["$count"] == "true"
        assert params["$select"] == "Id"

    def test_falls_back_to_value_length(self, client, respx_mock):
        respx_mock.get(VIEW_URL).respond(json={"value": [{"Id": 1}, {"Id": 2}]})
        assert client.count_view_entries("541", "2") == 2


@pytest.mark.asyncio
class TestAsyncListViewEntries:
    async def test_single_page(self, aclient, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(
            json={"@odata.context": "ctx", "value": [{"Id": 1}, {"Id": 2}]}
        )
        rows = await aclient.list_view_entries("541", "2")
        assert rows == [{"Id": 1}, {"Id": 2}]
        assert route.calls.last.request.url.query == b""

    async def test_select_sequence_is_comma_joined(self, aclient, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(json={"value": []})
        await aclient.list_view_entries("541", "2", select=["Id", "Entry_Status"])
        assert route.calls.last.request.url.params["$select"] == "Id,Entry_Status"

    async def test_follows_next_link_across_pages(self, aclient, respx_mock):
        route = respx_mock.get(VIEW_URL)
        route.side_effect = [
            httpx.Response(
                200, json={"value": [{"Id": 1}], "@odata.nextLink": f"{VIEW_URL}?page=2"}
            ),
            httpx.Response(200, json={"value": [{"Id": 2}]}),
        ]
        rows = await aclient.list_view_entries("541", "2")
        assert rows == [{"Id": 1}, {"Id": 2}]
        assert route.call_count == 2
        assert route.calls[1].request.url.params["page"] == "2"

    async def test_repeated_next_link_raises(self, aclient, respx_mock):
        looping = f"{VIEW_URL}?page=2"
        route = respx_mock.get(VIEW_URL)
        route.side_effect = [
            httpx.Response(200, json={"value": [{"Id": 1}], "@odata.nextLink": looping}),
            httpx.Response(200, json={"value": [{"Id": 1}], "@odata.nextLink": looping}),
        ]
        with pytest.raises(CognitoFormsError):
            await aclient.list_view_entries("541", "2")
        assert route.call_count == 2

    async def test_404_raises_not_found(self, aclient, respx_mock):
        respx_mock.get(VIEW_URL).respond(404)
        with pytest.raises(NotFoundError):
            await aclient.list_view_entries("541", "2")

    async def test_429_retried(self, aclient, respx_mock, sleeps):
        route = respx_mock.get(VIEW_URL)
        route.side_effect = [
            httpx.Response(429, headers={"Retry-After": "2"}),
            httpx.Response(200, json={"value": [{"Id": 1}]}),
        ]
        assert await aclient.list_view_entries("541", "2") == [{"Id": 1}]
        assert route.call_count == 2
        assert sleeps == [2.0]


@pytest.mark.asyncio
class TestAsyncCountViewEntries:
    async def test_reads_odata_count(self, aclient, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(json={"@odata.count": 243, "value": [{"Id": 1}]})
        assert await aclient.count_view_entries("541", "2") == 243
        params = route.calls.last.request.url.params
        assert params["$count"] == "true"
        assert params["$select"] == "Id"

    async def test_falls_back_to_value_length(self, aclient, respx_mock):
        respx_mock.get(VIEW_URL).respond(json={"value": [{"Id": 1}, {"Id": 2}]})
        assert await aclient.count_view_entries("541", "2") == 2


class TestOffOriginNextLink:
    def test_off_origin_next_link_raises_without_following(self, client, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(
            json={"value": [{"Id": 1}], "@odata.nextLink": "https://evil.example.com/odata"}
        )
        with pytest.raises(CognitoFormsError, match="off-origin"):
            client.list_view_entries("541", "2")
        assert route.call_count == 1

    @pytest.mark.asyncio
    async def test_async_off_origin_next_link_raises(self, aclient, respx_mock):
        route = respx_mock.get(VIEW_URL).respond(
            json={"value": [{"Id": 1}], "@odata.nextLink": "https://evil.example.com/odata"}
        )
        with pytest.raises(CognitoFormsError, match="off-origin"):
            await aclient.list_view_entries("541", "2")
        assert route.call_count == 1
