import re
from collections.abc import Awaitable, Callable
from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from findmeajob.link_health import LinkCheckResult, check_apply_link
from findmeajob.tools.jobs.listing import normalize_region, place_terms

STALE_POSTING_DAYS = 180

KNOCKOUT_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"automatically reject", re.I), "Posting says some applicants are automatically rejected."),
    (re.compile(r"only (?:open to|considering) (?:candidates|applicants) (?:who|that) (?:are|live)", re.I), "Geographic restriction on who may apply."),
    (
        re.compile(r"permanent residence.*\b(europe|eu|eea|united states|usa|uk)\b", re.I),
        "Permanent-residence requirement that may rule you out.",
    ),
    (re.compile(r"must (?:be|have).*?(?:located|based) in\b", re.I), "Location requirement in the posting."),
    (re.compile(r"work authorization.*?\b(required|must)\b", re.I), "Explicit work-authorization constraint."),
    (re.compile(r"not eligible|cannot (?:apply|be considered)", re.I), "Eligibility warning in the posting."),
]

EU_MARKERS = re.compile(r"\b(europe|european union|eu\b|eea|schengen)\b", re.I)
US_MARKERS = re.compile(r"\b(united states|u\.?s\.?a?\.?|america)\b", re.I)


class VettingIssue(BaseModel):
    kind: Literal["stale", "knockout", "apply_route", "apply_link", "warning"]
    message: str
    detail: str = ""


class VettingReport(BaseModel):
    issues: list[VettingIssue] = Field(default_factory=list)
    stale_days: int | None = None
    posting_date: str = ""

    @property
    def knockouts(self) -> list[VettingIssue]:
        return [issue for issue in self.issues if issue.kind == "knockout"]

    @property
    def blockers(self) -> list[VettingIssue]:
        return [issue for issue in self.issues if issue.kind in ("stale", "knockout", "apply_route")]


def _parse_posted_at(posted_at: str) -> date | None:
    text = (posted_at or "").strip()[:10]
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def posting_age_days(posted_at: str, today: date | None = None) -> int | None:
    posted = _parse_posted_at(posted_at)
    if not posted:
        return None
    today = today or datetime.now(UTC).date()
    return (today - posted).days


def _candidate_places(profile: dict[str, Any]) -> set[str]:
    location = profile.get("location", "")
    region_hint = profile.get("work_authorization", "")
    places: set[str] = set()
    for text in (location, region_hint):
        if not text:
            continue
        lowered = text.lower()
        for token in re.findall(r"[\w-]+", lowered):
            places.add(token)
        for country in ("nigeria", "germany", "united kingdom", "united states"):
            if country in lowered:
                places.add(country)
        for term in place_terms(normalize_region(text)):
            places.add(term.lower())
    return places


def _knockout_conflicts(text: str, profile: dict[str, Any]) -> list[VettingIssue]:
    issues: list[VettingIssue] = []
    candidate = _candidate_places(profile)
    geo_unknown = not candidate
    european = bool(EU_MARKERS.search(text)) and not bool(US_MARKERS.search(text))
    american = bool(US_MARKERS.search(text)) and not bool(EU_MARKERS.search(text))
    in_europe = any(
        term in candidate
        for term in (
            "europe",
            "germany",
            "berlin",
            "france",
            "netherlands",
            "spain",
            "united kingdom",
            "uk",
            "london",
        )
    )
    in_us = any(term in candidate for term in ("united states", "usa", "us", "america"))
    in_africa = any(term in candidate for term in ("nigeria", "lagos", "abuja", "africa"))
    for pattern, summary in KNOCKOUT_PATTERNS:
        match = pattern.search(text)
        if not match:
            continue
        snippet = text[max(0, match.start() - 40) : match.end() + 80].strip()
        conflict = False
        if not geo_unknown:
            if european and in_africa and not in_europe:
                conflict = True
            if american and in_africa and not in_us:
                conflict = True
            if "europe" in snippet.lower() and in_africa and not in_europe:
                conflict = True
            if ("united states" in snippet.lower() or " u.s" in snippet.lower()) and in_africa and not in_us:
                conflict = True
        auto_reject = "automatically reject" in match.group(0).lower()
        if geo_unknown or conflict or auto_reject:
            kind: Literal["knockout", "warning"] = (
                "knockout" if (conflict or auto_reject) else "warning"
            )
            issues.append(VettingIssue(kind=kind, message=summary, detail=snippet[:240]))
        else:
            issues.append(VettingIssue(kind="warning", message=summary, detail=snippet[:240]))
    return issues


async def vet_posting(
    posting: dict[str, Any],
    profile: dict[str, Any],
    *,
    stale_days: int = STALE_POSTING_DAYS,
    link_fetch: Callable[[str, str], Awaitable[Any]] | None = None,
) -> VettingReport:
    issues: list[VettingIssue] = []
    age = posting_age_days(posting.get("posted_at", ""))
    report = VettingReport(stale_days=age, posting_date=(posting.get("posted_at") or "")[:10])
    if age is not None and age > stale_days:
        issues.append(
            VettingIssue(
                kind="stale",
                message=f"Posting looks stale ({age} days old).",
                detail=f"Last posted {report.posting_date or 'unknown'}.",
            )
        )
    description = f"{posting.get('title', '')}\n{posting.get('description', '')}\n{posting.get('location', '')}"
    issues.extend(_knockout_conflicts(description, profile))
    apply_url = (posting.get("apply_url") or posting.get("url") or "").strip()
    apply_route = posting.get("apply_route") or ""
    email_route = apply_route == "email" or apply_url.lower().startswith("mailto:") or bool(posting.get("apply_email"))
    if not apply_url and not email_route:
        issues.append(
            VettingIssue(
                kind="apply_route",
                message="No apply URL on the posting.",
                detail="Clerk may stop on the job board unless an employer link is found.",
            )
        )
    elif email_route:
        pass
    else:
        link = await check_apply_link(apply_url, link_fetch)
        if link.status == "dead":
            issues.append(
                VettingIssue(
                    kind="apply_link",
                    message="Apply link looks dead.",
                    detail=link.detail,
                )
            )
        elif link.status == "blocked":
            issues.append(
                VettingIssue(
                    kind="warning",
                    message="Apply link may be bot-blocked over HTTP.",
                    detail=link.detail,
                )
            )
    report.issues = issues
    return report


def hard_skip_before_judge(report: VettingReport) -> str | None:
    if report.knockouts:
        return report.knockouts[0].message
    for issue in report.issues:
        if issue.kind in ("stale", "apply_link", "apply_route"):
            return issue.message
    return None