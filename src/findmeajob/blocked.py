from typing import Any, Literal

WaitingOn = Literal["user", "employer", "system"]


def blocked(
    code: str,
    *,
    detail: str,
    title: str | None = None,
    waiting_on: WaitingOn = "user",
    **extra: Any,
) -> dict[str, Any]:
    return {
        "code": code,
        "title": title or _TITLES.get(code, "Blocked"),
        "detail": detail,
        "waiting_on": waiting_on,
        **extra,
    }


_TITLES = {
    "clerk_approval_queue": "Clerk needs your answers",
    "missing_profile_facts": "Missing profile facts",
    "chrome_unavailable": "Chrome not available",
    "apply_route_missing": "No apply route",
    "form_stuck": "Form stuck",
    "form_validation": "Form validation failed",
    "submit_unconfirmed": "Submission not confirmed",
    "captcha_or_login": "Captcha or login required",
    "chrome_timeout": "Browser timed out",
    "chrome_crash": "Browser error",
    "form_too_long": "Form too many steps",
    "auth_required": "Sign-in required",
    "gmail_unavailable": "Gmail not connected",
    "email_send_failed": "Email send failed",
    "forms_upload_failed": "Form file upload failed",
    "rate_limited": "Rate limited",
}


def blocked_message(reason: dict[str, Any] | None) -> str:
    if not reason:
        return ""
    return reason.get("detail") or reason.get("title") or ""


def index_blocked(application: dict[str, Any] | None) -> dict[str, str]:
    if not application:
        return {}
    reason = application.get("blocked_reason") or {}
    if not reason and application.get("blocked"):
        return {"blocked_code": "legacy", "waiting_on": "user"}
    if not reason:
        return {}
    return {
        "blocked_code": str(reason.get("code", "")),
        "waiting_on": str(reason.get("waiting_on", "user")),
    }