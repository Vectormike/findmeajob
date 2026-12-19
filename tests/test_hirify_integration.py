import httpx
import pytest

from findmeajob.tools.jobs.hirify import hirify_healthcheck


async def test_hirify_healthcheck_validates_key():
    class Response:
        status_code = 200

        def raise_for_status(self):
            return None

        def json(self):
            return {"vacancies": []}

    class Client:
        last: dict | None = None

        async def post(self, url, json=None, headers=None, timeout=None):
            Client.last = {"url": url, "json": json, "headers": headers}
            return Response()

    assert await hirify_healthcheck(Client(), "secret") == "Hirify API accepted the key."
    assert Client.last["headers"]["Authorization"] == "Bearer secret"
    assert Client.last["json"]["limit"] == 1


async def test_hirify_healthcheck_raises_on_unauthorized(monkeypatch):
    class Response:
        status_code = 401

        def raise_for_status(self):
            raise httpx.HTTPStatusError("nope", request=None, response=self)

    class Client:
        async def post(self, url, json=None, headers=None, timeout=None):
            return Response()

    with pytest.raises(httpx.HTTPStatusError):
        await hirify_healthcheck(Client(), "bad")