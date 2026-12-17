from datetime import UTC, date, datetime, timedelta

import pytest

from findmeajob.link_health import clear_link_cache
from findmeajob.vetting import hard_skip_before_judge, posting_age_days, vet_posting

PROFILE_NG = {"location": "Lagos, Nigeria", "work_authorization": "Nigeria"}


def test_posting_age_counts_days_from_iso_date():
    today = date(2026, 1, 1)
    posted = (today - timedelta(days=200)).isoformat()
    assert posting_age_days(posted, today=today) == 200


@pytest.mark.asyncio
async def test_stale_posting_is_flagged():
    old = (datetime.now(UTC).date() - timedelta(days=400)).isoformat()
    report = await vet_posting({"posted_at": old, "title": "Eng", "description": "Build APIs.", "url": "https://x"}, PROFILE_NG)
    assert any(issue.kind == "stale" for issue in report.issues)


@pytest.mark.asyncio
async def test_europe_residence_knockout_surfaces_for_nigeria_profile():
    text = (
        "Is your permanent residence in Europe? Candidates outside Europe are automatically rejected."
    )
    report = await vet_posting(
        {
            "posted_at": "2026-01-01",
            "title": "Backend Engineer",
            "description": text,
            "url": "https://apply.example/j/1",
            "apply_url": "https://apply.example/j/1",
        },
        PROFILE_NG,
    )
    assert report.knockouts
    assert "Europe" in report.knockouts[0].detail or report.knockouts[0].message
    assert hard_skip_before_judge(report)


def test_hard_skip_ignores_warnings_only():
    from findmeajob.vetting import VettingIssue, VettingReport

    report = VettingReport(issues=[VettingIssue(kind="warning", message="Maybe blocked", detail="")])
    assert hard_skip_before_judge(report) is None