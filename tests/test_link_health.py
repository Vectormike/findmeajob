import pytest

from findmeajob.link_health import check_apply_link, clear_link_cache


class FakeResponse:
    def __init__(self, status_code: int) -> None:
        self.status_code = status_code


@pytest.mark.asyncio
async def test_dead_link_detected_from_404():
    clear_link_cache()

    async def fetch(url: str, method: str):
        return FakeResponse(404)

    result = await check_apply_link("https://apply.example/job/1", fetch)
    assert result.status == "dead"
    assert result.http_status == 404


@pytest.mark.asyncio
async def test_blocked_bot_response_is_not_marked_dead():
    clear_link_cache()

    async def fetch(url: str, method: str):
        return FakeResponse(403)

    result = await check_apply_link("https://apply.example/job/2", fetch)
    assert result.status == "blocked"


@pytest.mark.asyncio
async def test_link_results_are_cached():
    clear_link_cache()
    calls = {"n": 0}

    async def fetch(url: str, method: str):
        calls["n"] += 1
        return FakeResponse(200)

    url = "https://apply.example/job/3"
    assert (await check_apply_link(url, fetch)).status == "ok"
    assert (await check_apply_link(url, fetch)).status == "ok"
    assert calls["n"] == 1