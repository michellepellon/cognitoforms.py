# cognitoforms

A Python client library for the [Cognito Forms REST API](https://www.cognitoforms.com/), with synchronous and asynchronous clients built on [httpx](https://www.python-httpx.org/).

The vendored OpenAPI reference lives at [`docs/CognitoFormsOpenAPI.json`](docs/CognitoFormsOpenAPI.json).

## Install

Requires Python 3.11+.

```bash
uv add cognitoforms
# or, from a checkout of this repository:
uv sync
```

## Authentication

Every request is sent with an `Authorization: Bearer <api_key>` header. Pass the key explicitly or set the `COGNITOFORMS_API_KEY` environment variable:

```python
from cognitoforms import CognitoFormsClient

client = CognitoFormsClient(api_key="your-api-key")   # explicit
client = CognitoFormsClient()                          # falls back to COGNITOFORMS_API_KEY
```

If neither is provided, the constructor raises `CognitoFormsError`.

## Quick start

Both clients are context managers; they can also be used without `with` if you call `.close()` yourself.

```python
from cognitoforms import CognitoFormsClient

with CognitoFormsClient() as client:
    forms = client.list_forms()
    entry = client.create_entry(forms[0]["Id"], {"Name": "Ada Lovelace"})
```

```python
import asyncio
from cognitoforms import AsyncCognitoFormsClient

async def main():
    async with AsyncCognitoFormsClient() as client:
        forms = await client.list_forms()

asyncio.run(main())
```

### Constructor options

```python
CognitoFormsClient(
    api_key=None,            # str | None; falls back to COGNITOFORMS_API_KEY
    base_url="https://www.cognitoforms.com/api",
    timeout=30.0,            # seconds, applied to the underlying httpx client
    max_retries=3,           # 0 disables retries
    transport=None,          # optional httpx transport (see Testing below)
)
```

`AsyncCognitoFormsClient` takes the same options (its `transport` must be an `httpx.AsyncBaseTransport`).

## Methods

Method names and signatures are identical on both clients; on `AsyncCognitoFormsClient` each one is awaitable. Entries are plain `dict`s — form fields are dynamic per form, so no static models are generated. Use `get_form_schema` to discover the fields a form accepts.

### Forms

```python
client.list_forms()                                   # -> list[dict]
client.get_form_schema(form_id,
                       for_input=False,               # schema for API input vs. output
                       include_links=False)           # -> dict
client.set_public_link_availability(form_id,
                                    start=None,       # datetime or ISO 8601 str
                                    end=None,         # datetime or ISO 8601 str
                                    message=None)     # -> dict
```

`datetime` values are serialized to ISO 8601 automatically; pass timezone-aware datetimes to be explicit about the offset.

### Entries

```python
client.create_entry(form_id, entry)                   # POST, -> created entry dict
client.get_entry(form_id, entry_id)                   # -> dict
client.update_entry(form_id, entry_id, entry)         # PATCH (partial), -> updated entry dict
client.delete_entry(form_id, entry_id)                # -> None (API returns 204)
```

`entry` is a dict of form fields, optionally including `"Entry"` metadata:

```python
client.create_entry("my-form-id", {
    "Name": {"First": "Ada", "Last": "Lovelace"},
    "Email": "ada@example.com",
    "Entry": {"Action": "Submit", "Role": "Public"},  # Action: Submit|Update; Role: Public|Internal|Reviewer
})
```

### Views (bulk entry listing)

Saved entry views can be listed in bulk through the OData endpoint — the practical way to fetch every entry of a form, since the REST entries endpoint is per-entry only.

```python
client.list_view_entries(form_id, view_id,
                         select=None)          # str | sequence of str; -> list[dict]
client.count_view_entries(form_id, view_id)    # -> int (via OData $count)
```

```python
with CognitoFormsClient(timeout=120.0) as client:
    rows = client.list_view_entries("541", "2", select=["Id", "Entry_DateSubmitted"])
    for row in rows:
        print(row["Id"])
```

```python
async with AsyncCognitoFormsClient(timeout=120.0) as client:
    total = await client.count_view_entries("541", "2")
    rows = await client.list_view_entries("541", "2")
```

**Finding the ids.** These are the numeric ids from the Entries page sync URL in the Cognito Forms UI — for `.../api/odata/Forms(541)/Views(2)/Entries`, the form id is `"541"` and the view id is `"2"` (the "All Entries" view is typically a low number like `2`).

**Rows are flattened view columns, not full entries.** Each row contains the columns configured on the view, with section fields flattened to `Section_Field` keys (e.g. `Entry_DateSubmitted`, `Entry_Status`), and an `Id` holding the entry number. Repeating sections are omitted or flattened. For the full nested entry, pass the id to the REST endpoint: `client.get_entry(form_id, str(row["Id"]))`.

`select` narrows the returned columns (column names are case-sensitive); pass a string (`"Id,Entry_Status"`) or a sequence (`["Id", "Entry_Status"]`).

**The server ignores `$top`, `$skip`, `$filter`, and `$orderby`** — the full view is always returned, so this library deliberately exposes no filtering or paging parameters. Filter the returned rows in Python instead. If the server ever emits an `@odata.nextLink`, it is followed automatically.

**Large views are slow server-side** (roughly 80 seconds for a 5,600-entry form). Raise the constructor `timeout` for big views:

```python
client = CognitoFormsClient(timeout=300.0)
```

### Imports

```python
client.import_entries(form_id,
                      file,                  # bytes or a binary file object (.xlsx or .csv)
                      filename,              # e.g. "entries.csv"
                      import_mode="CreateNew",   # CreateNew | UpdateExisting | SyncEntries
                      email=None)            # optional notification address; -> dict
client.get_import_status(form_id, import_id) # -> dict
```

### Files and documents

```python
client.upload_file(file, filename, content_type=None)   # -> dict with "Id"
client.get_file(form_id, entry_id, file_id)              # -> bytes
client.get_document(form_id, entry_id, template_id)      # -> bytes
client.iter_file(form_id, entry_id, file_id,
                 chunk_size=65536)                       # -> iterator of bytes
client.iter_document(form_id, entry_id, template_id,
                     chunk_size=65536)                   # -> iterator of bytes
```

`upload_file` returns a file reference whose `Id` can be attached to an entry; unattached uploads expire after 48 hours.

### Streaming downloads

`get_file`/`get_document` buffer the whole body in memory and return `bytes` — fine for typical documents. Prefer `iter_file`/`iter_document` when downloads are large (or you're writing straight to disk or another stream) so memory use stays bounded at `chunk_size`. The streaming variants apply the same retry and error mapping as their buffering counterparts, and the underlying response is closed even if you stop consuming early.

```python
with CognitoFormsClient() as client, open("report.pdf", "wb") as out:
    for chunk in client.iter_document("my-form-id", "42", "template-id"):
        out.write(chunk)
```

On `AsyncCognitoFormsClient` they return async iterators:

```python
async with AsyncCognitoFormsClient() as client:
    async for chunk in client.iter_file("my-form-id", "42", "file-id"):
        out.write(chunk)
```

## Error handling

API errors raise typed exceptions from `cognitoforms.exceptions`, all subclasses of `CognitoFormsError`:

| Exception | Status |
| --- | --- |
| `BadRequestError` | 400 |
| `AuthenticationError` | 401 |
| `PermissionDeniedError` | 403 |
| `NotFoundError` | 404 |
| `ConflictError` | 409 |
| `RateLimitError` | 429 (carries `retry_after: float \| None`) |
| `ServerError` | 5xx |
| `CognitoFormsAPIError` | any other 4xx, and the base of all of the above |

Every `CognitoFormsAPIError` carries `status_code`, `message`, `error_type`, `support_code`, `data`, and the raw httpx `response`. Error bodies are parsed defensively — empty or non-JSON bodies fall back to a generic `HTTP <status>` message.

Transport-level failures (DNS errors, refused connections, timeouts — anything where no HTTP response was received) raise `APIConnectionError`, also a `CognitoFormsError` subclass but **not** a `CognitoFormsAPIError`. The message names the request method and URL, and the original httpx exception is attached as `__cause__`.

```python
from cognitoforms import CognitoFormsClient, NotFoundError

with CognitoFormsClient() as client:
    try:
        entry = client.get_entry("my-form-id", "999")
    except NotFoundError as exc:
        print(exc.status_code, exc.message, exc.support_code)
```

## Retry behavior

Failed requests are retried up to `max_retries` times (default 3; `0` disables):

- **429 Too Many Requests** — retried for every method, including POST (a 429 means the request was not processed). The `Retry-After` header is honored when present; otherwise exponential backoff applies.
- **502 / 503 / 504** — retried for GET, PATCH, and DELETE. POST is not retried on gateway errors because the request may have been processed.
- **500** — never retried.
- **Connect failures** (`httpx.ConnectError`, `httpx.ConnectTimeout`) — retried for every method, including POST: the connection was never established, so the server cannot have seen the request.
- **Other transport errors** (e.g. `httpx.ReadTimeout`, `httpx.ReadError`) — retried for GET, PATCH, and DELETE only, same as gateway errors, because the request may already have been processed.

Backoff starts at ~0.5 s, doubles per attempt, is capped at 8 s, and is jittered (50–100% of the computed delay). When retries are exhausted, the mapped exception for the last response is raised — or `APIConnectionError` (with the underlying httpx error as `__cause__`) if the last attempt failed at the transport level.

## Logging

The library logs to the `cognitoforms` logger via the standard `logging` module: a DEBUG line per request and response, and a WARNING line for each retry (the reason, attempt number, and delay). The Authorization header, your API key, and request/response bodies are never logged — bodies may contain form PII.

```python
import logging

logging.basicConfig(level=logging.WARNING)            # see retry warnings
logging.getLogger("cognitoforms").setLevel(logging.DEBUG)  # see every request/response
```

## Testing your integration

The `transport` argument passes through to the underlying httpx client, which is the standard httpx mechanism for routing requests in tests — for example `httpx.MockTransport`, or [respx](https://lundberg.github.io/respx/), which this library's own test suite uses:

```python
import httpx
from cognitoforms import CognitoFormsClient

def handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=[{"Id": "form-1"}])

client = CognitoFormsClient(api_key="test", transport=httpx.MockTransport(handler))
assert client.list_forms() == [{"Id": "form-1"}]
```

## Development

```bash
uv sync                      # install dependencies
uv run pytest                # unit + integration tests (e2e excluded by default)
uv run ruff check            # lint
uv run ruff format --check   # formatting
uv run mypy                  # type check (strict)
```

End-to-end smoke tests hit the real API and are excluded from the default run. To run them:

```bash
export COGNITOFORMS_API_KEY="your-api-key"
export COGNITOFORMS_TEST_FORM_ID="optional-form-id"   # otherwise the first listed form is used
uv run pytest -m e2e
```
