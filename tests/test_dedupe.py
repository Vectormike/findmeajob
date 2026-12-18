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


def test_dedupe_collapses_same_role():
    a = Listing(source="remotive", title="SRE", company="Beta", url="https://a")
    b = Listing(source="jobicy", title="SRE", company="Beta", url="https://b", description="Longer description here.")
    found = dedupe_listings([a, b])
    assert len(found) == 1