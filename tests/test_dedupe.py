from findmeajob.tools.jobs.dedupe import dedupe_listings, prefer_listing
from findmeajob.tools.jobs.listing import Listing


def test_prefers_direct_ats_over_linkedin():
    linkedin = Listing(
        source="linkedin",
        title="Backend Engineer",
        company="Acme",
        url="https://linkedin.com/jobs/1",
        apply_url="https://linkedin.com/jobs/1",
        apply_route="linkedin_easy_apply",
    )
    greenhouse = Listing(
        source="remoteok",
        title="Backend Engineer",
        company="Acme",
        url="https://remoteok.com/job/1",
        apply_url="https://boards.greenhouse.io/acme/jobs/9",
    )
    chosen = prefer_listing(linkedin, greenhouse)
    assert "greenhouse" in chosen.apply_url
    assert set(chosen.alt_sources) == {"linkedin", "remoteok"}


def test_prefer_listing_does_not_copy_weaker_linkedin_apply_url():
    remoteok = Listing(
        source="remoteok",
        title="Backend Engineer",
        company="Acme",
        url="https://remoteok.com/job/1",
        apply_url="",
    )
    linkedin = Listing(
        source="linkedin",
        title="Backend Engineer",
        company="Acme",
        url="https://linkedin.com/jobs/1",
        apply_url="https://linkedin.com/jobs/1",
    )
    chosen = prefer_listing(remoteok, linkedin)
    assert chosen.source == "remoteok"
    assert chosen.apply_url == ""


def test_alt_sources_accumulate_across_three_merges():
    a = Listing(source="linkedin", title="SRE", company="Beta", url="https://a", alt_sources=["linkedin", "remoteok"])
    b = Listing(source="hirify", title="SRE", company="Beta", url="https://b")
    chosen = prefer_listing(a, b)
    assert set(chosen.alt_sources) == {"hirify", "linkedin", "remoteok"}


def test_distinct_parenthetical_titles_stay_separate():
    backend = Listing(source="a", title="Engineer (Backend)", company="Acme", url="https://a")
    frontend = Listing(source="b", title="Engineer (Frontend)", company="Acme", url="https://b")
    assert len(dedupe_listings([backend, frontend])) == 2


def test_dedupe_collapses_same_role():
    a = Listing(source="remotive", title="SRE", company="Beta", url="https://a")
    b = Listing(source="jobicy", title="SRE", company="Beta", url="https://b", description="Longer description here.")
    found = dedupe_listings([a, b])
    assert len(found) == 1