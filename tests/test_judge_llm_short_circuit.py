from unittest.mock import AsyncMock, patch

import pytest
from langgraph.store.memory import InMemoryStore

from findmeajob.agents.deps import Deps
from findmeajob.agents.judge import run
from findmeajob.vetting import VettingIssue, VettingReport
from tests.conftest import POSTING
from tests.fakes import FakeModel


@pytest.mark.asyncio
async def test_judge_skips_llm_on_hard_vet(tmp_path):
    store = InMemoryStore()
    deps = Deps(model=FakeModel(), data_dir=tmp_path, link_fetch=None)
    report = VettingReport(issues=[VettingIssue(kind="apply_link", message="Apply link looks dead.", detail="404")])
    with patch("findmeajob.agents.judge.vet_posting", AsyncMock(return_value=report)):
        result = await run({"case_id": "c1", "posting": POSTING}, deps, store)
    assert result["stage"] == "skipped"
    assert result["fit"]["recommendation"] == "skip"
    assert result["llm_usage"][0]["short_circuited"] is True
    assert deps.model.prompts == []