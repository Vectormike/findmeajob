import re
from typing import Any, Literal
from urllib.parse import parse_qs, unquote, urlparse

ApplyRoute = Literal["browser", "email", "linkedin_easy_apply", "google_forms"]

EMAIL_IN_TEXT = re.compile(
    r"(?:mailto:|apply(?:\s+now)?\s+(?:to|at|via)\s+|send\s+(?:your\s+)?(?:cv|resume)\s+to\s+)"
    r"[\s:]*"
    r"([a-zA-Z0-9._%+-]+@(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,})",
    re.I,
)
HR_EMAIL = re.compile(
    r"\b(?:careers|jobs|hiring|recruit(?:ing)?|talent|hr)@(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}\b",
    re.I,
)
ATS_HOST_MARKERS = (
    "greenhouse.io",
    "greenhouse.com",
    "lever.co",
    "ashbyhq.com",
    "myworkdayjobs.com",
    "workday.com",
    "smartrecruiters.com",
    "bamboohr.com",
)


def _host(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def classify_url(url: str) -> ApplyRoute:
    text = (url or "").strip()
    if not text:
        return "browser"
    lowered = text.lower()
    if lowered.startswith("mailto:"):
        return "email"
    host = _host(text)
    if "docs.google.com" in host and "/forms/" in lowered:
        return "google_forms"
    if "linkedin.com" in host and "/jobs/" in lowered:
        return "linkedin_easy_apply"
    return "browser"


def parse_mailto(url: str) -> str:
    parsed = urlparse(url)
    if parsed.scheme.lower() != "mailto":
        return ""
    target = unquote((parsed.path or "").strip())
    if target:
        return target.split(",")[0].strip()
    query = parse_qs(parsed.query)
    if "to" in query and query["to"]:
        return query["to"][0].strip()
    return ""


def detect_email_in_text(text: str) -> str | None:
    for pattern in (EMAIL_IN_TEXT, HR_EMAIL):
        match = pattern.search(text or "")
        if match:
            return match.group(1) if match.lastindex else match.group(0)
    return None


def ats_direct_score(apply_url: str) -> int:
    host = _host(apply_url)
    if not host:
        return 0
    if any(marker in host for marker in ATS_HOST_MARKERS):
        return 100
    if classify_url(apply_url) == "google_forms":
        return 80
    if "linkedin.com" in host:
        return 20
    return 40


def resolve_apply_target(posting: dict[str, Any]) -> tuple[str, ApplyRoute, str]:
    """Return (effective_url, apply_route, apply_email)."""
    apply_url = (posting.get("apply_url") or "").strip()
    page_url = (posting.get("url") or "").strip()
    description = posting.get("description") or ""

    if apply_url.startswith("mailto:"):
        email = parse_mailto(apply_url)
        return apply_url, "email", email

    route = classify_url(apply_url) if apply_url else "browser"
    if route != "browser":
        return apply_url or page_url, route, ""

    email = detect_email_in_text(description)
    if email and not apply_url:
        return f"mailto:{email}", "email", email

    effective = apply_url or page_url
    route = classify_url(effective)
    return effective, route, ""


async def enrich_posting_apply_route(posting: dict[str, Any], employer_resolver: Any | None = None) -> None:
    """Set apply_url, apply_route, and apply_email on posting when missing or improvable."""
    if not posting.get("apply_url") and employer_resolver:
        try:
            employer = await employer_resolver(posting)
            if employer:
                posting["apply_url"] = employer
        except Exception:
            pass

    url, route, email = resolve_apply_target(posting)
    if route == "email" and email:
        posting["apply_email"] = email
        posting["apply_url"] = posting.get("apply_url") or f"mailto:{email}"
    posting["apply_route"] = route
    listing_url = (posting.get("url") or "").strip()
    if (
        not posting.get("apply_url")
        and url
        and url != listing_url
        and route in ("email", "linkedin_easy_apply", "google_forms")
    ):
        posting["apply_url"] = url