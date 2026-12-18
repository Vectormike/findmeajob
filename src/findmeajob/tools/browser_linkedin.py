from typing import Any

AUTH_MARKERS = (
    "sign in",
    "join linkedin",
    "checkpoint",
    "security verification",
    "captcha",
    "authwall",
)
EASY_APPLY_MARKERS = ("easy apply", "apply now", "continue applying")


async def linkedin_auth_required(page: Any) -> bool:
    url = (page.url or "").lower()
    if any(token in url for token in ("login", "checkpoint", "authwall")):
        return True
    try:
        text = (await page.inner_text("body")).lower()
    except Exception:
        return False
    return any(marker in text for marker in AUTH_MARKERS)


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