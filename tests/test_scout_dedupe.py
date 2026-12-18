import pytest

from findmeajob.agents import scout
from findmeajob.memory import CASES
from findmeajob.tools.jobs.listing import Listing


@pytest.mark.asyncio
async def test_scout_upgrades_apply_url_when_later_source_is_better(workflow, monkeypatch):
    linkedin = Listing(
        source="linkedin",
        title="Backend Engineer",
        company="Acme",
        url="https://linkedin.com/jobs/1",
        apply_url="https://linkedin.com/jobs/1",
        description="Node.js",
        location="Berlin",
    )
    greenhouse = Listing(
        source="remoteok",
        title="Backend Engineer",
        company="Acme",
        url="https://remoteok.com/job/9",
        apply_url="https://boards.greenhouse.io/acme/jobs/9",
        description="Node.js",
        location="Berlin",
    )

    async def batches(region, skill, arrangement, the_muse_api_key=None, title_only=False, hirify_api_key=None):
        yield [linkedin]
        yield [greenhouse]

    monkeypatch.setattr(scout, "search_job_batches", batches)

    opened = await scout.run(workflow, "germany", "Node.js", "any", 20)

    assert opened == 1
    cases = [item for item in await workflow.store.asearch(CASES) if item.key]
    posting = cases[0].value
    assert "greenhouse" in posting.get("url", "") or "greenhouse" in str(
        (await workflow.case(cases[0].key)).get("posting", {}).get("apply_url", "")
    )