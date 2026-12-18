from typing import Any

LOGIN_URL_MARKERS = ("login", "checkpoint", "authwall", "signup", "uas/")


async def linkedin_auth_required(page: Any) -> bool:
    """True when the browser is on a LinkedIn login or checkpoint page."""
    url = (page.url or "").lower()
    return any(marker in url for marker in LOGIN_URL_MARKERS)


async def ensure_easy_apply(page: Any) -> bool:
    """Click an Easy Apply entry point when present. Returns False when none found."""
    selectors = (
        'button:has-text("Easy Apply")',
        'button:has-text("Apply")',
        'a:has-text("Easy Apply")',
    )
    for selector in selectors:
        locator = page.locator(selector).first
        try:
            if await locator.is_visible(timeout=1500):
                await locator.click()
                return True
        except Exception:
            continue
    return False