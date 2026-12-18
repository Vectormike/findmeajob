from dataclasses import dataclass
from typing import Literal

Effort = Literal["low", "medium", "high"]

FAST_MODEL_TASKS = frozenset(
    {
        "courier",
        "clerk",
        "chaser",
        "archivist",
        "critic",
        "cv_extract",
        "scout_extract",
        "research_salary",
        "mailer",
    }
)


@dataclass(frozen=True)
class LlmTaskSpec:
    effort: Effort
    timeout_seconds: int
    use_fast_model: bool = False


TASKS: dict[str, LlmTaskSpec] = {
    "judge": LlmTaskSpec("high", 120),
    "tailor": LlmTaskSpec("high", 180),
    "brief": LlmTaskSpec("high", 150),
    "courier": LlmTaskSpec("low", 45, use_fast_model=True),
    "clerk": LlmTaskSpec("low", 90, use_fast_model=True),
    "chaser": LlmTaskSpec("low", 60, use_fast_model=True),
    "archivist": LlmTaskSpec("low", 60, use_fast_model=True),
    "critic": LlmTaskSpec("medium", 90),
    "cv_extract": LlmTaskSpec("low", 60, use_fast_model=True),
    "scout_extract": LlmTaskSpec("low", 75, use_fast_model=True),
    "research_salary": LlmTaskSpec("low", 90, use_fast_model=True),
    "mailer": LlmTaskSpec("low", 75, use_fast_model=True),
}


def spec(task: str) -> LlmTaskSpec:
    return TASKS.get(task, LlmTaskSpec("medium", 90))