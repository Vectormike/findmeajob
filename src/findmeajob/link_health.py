import time
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from pydantic import BaseModel

ApplyLinkStatus = Literal["ok", "dead", "blocked", "unknown"]


class LinkCheckResult(BaseModel):
    status: ApplyLinkStatus
    http_status: int | None = None
    detail: str = ""


_cache: dict[str, tuple[float, LinkCheckResult]] = {}
CACHE_SECONDS = 300


async def check_apply_link(
    url: str,
    fetch: Callable[[str, str], Awaitable[Any]] | None = None,
    *,
    cache_seconds: int = CACHE_SECONDS,
) -> LinkCheckResult:
    url = (url or "").strip()
    if not url:
        return LinkCheckResult(status="unknown", detail="No URL to check.")
    now = time.monotonic()
    cached = _cache.get(url)
    if cached and now - cached[0] < cache_seconds:
        return cached[1]
    if fetch is None:
        result = LinkCheckResult(status="unknown", detail="Link health check skipped.")
        _cache[url] = (now, result)
        return result
    try:
        response = await fetch(url, "HEAD")
        status = getattr(response, "status_code", None) or 0
        if status in (404, 410):
            result = LinkCheckResult(status="dead", http_status=status, detail=f"HTTP {status}")
        elif status in (401, 403, 429):
            result = LinkCheckResult(status="blocked", http_status=status, detail=f"HTTP {status} (may still work in a browser)")
        elif 200 <= status < 400:
            result = LinkCheckResult(status="ok", http_status=status, detail=f"HTTP {status}")
        elif status in (405, 501):
            response = await fetch(url, "GET")
            status = getattr(response, "status_code", None) or status
            if status in (404, 410):
                result = LinkCheckResult(status="dead", http_status=status, detail=f"HTTP {status}")
            elif 200 <= status < 400:
                result = LinkCheckResult(status="ok", http_status=status, detail=f"HTTP {status}")
            else:
                result = LinkCheckResult(status="unknown", http_status=status, detail=f"HTTP {status}")
        else:
            result = LinkCheckResult(status="unknown", http_status=status, detail=f"HTTP {status}")
    except Exception as error:
        result = LinkCheckResult(status="unknown", detail=str(error)[:200])
    _cache[url] = (now, result)
    return result


def clear_link_cache() -> None:
    _cache.clear()