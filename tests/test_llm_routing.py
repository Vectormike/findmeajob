import pytest

from findmeajob.agents.deps import Deps
from findmeajob.config import Settings
from findmeajob.agents.courier import MailRead
from findmeajob.llm import agent_ask, usage_record_short_circuit
from findmeajob.llm_tasks import spec
from tests.fakes import FakeModel


@pytest.mark.parametrize(
    "task, effort",
    [
        ("judge", "high"),
        ("tailor", "high"),
        ("courier", "low"),
        ("clerk", "low"),
        ("critic", "medium"),
    ],
)
def test_task_specs(task: str, effort: str):
    assert spec(task).effort == effort


@pytest.mark.asyncio
async def test_agent_ask_sets_reasoning_effort_on_fake_model(tmp_path):
    deps = Deps(model=FakeModel(), data_dir=tmp_path, settings=Settings(xai_api_key="test", xai_model="grok-4.7"))
    await agent_ask(deps, "tailor", MailRead, "system", "user")
    assert deps.model.copies == [{"reasoning_effort": "high"}]
    await agent_ask(deps, "courier", MailRead, "system", "user")
    assert deps.model.copies[-1] == {"reasoning_effort": "low"}


def test_usage_record_short_circuit_shape():
    record = usage_record_short_circuit("judge", "hard_vet")
    assert record["short_circuited"] is True
    assert record["task"] == "judge"
    assert record["reason"] == "hard_vet"


def test_effective_fast_model_defaults_to_primary():
    settings = Settings(xai_model="grok-4.7")
    assert settings.effective_fast_model() == "grok-4.7"
    settings = Settings(xai_model="grok-4.7", xai_fast_model="grok-fast")
    assert settings.effective_fast_model() == "grok-fast"