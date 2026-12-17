import json
import re
from typing import Any, Literal

from langgraph.store.base import BaseStore
from pydantic import BaseModel, Field

from findmeajob.agents.deps import Deps
from findmeajob.clerk_queue import approved_value, profile_answer
from findmeajob.llm import LOW_EFFORT, ask
from findmeajob.memory import profile_context, read_profile
from findmeajob.state import CaseState, posting_text
from findmeajob.tools.jobs.listing import html_to_text

SALARY_FIELD = re.compile(r"salary|compensation|pay|remuneration|expected", re.I)

SYSTEM = (
    "You are Clerk. You answer job application form fields for the candidate. "
    "Use the profile for personal facts, the tailored CV for experience, and the posting for role details. "
    "Never invent employers, dates, skills, or events. "
    "For salary or pay fields, use only an approved salary value supplied in the prompt; if none is approved, "
    "leave the value empty and set grounded to false. "
    "For market or role questions, answer from public industry knowledge only when grounded in the profile or CV. "
    "For behavioural questions, use a profile story or CV evidence; otherwise set grounded to false. "
    "For select or radio fields, the value must match an option label. For checkboxes, answer yes or no. "
    "Use YYYY-MM-DD for date fields unless the label requests another format. "
    "A referral, friend, how-did-you-hear, or equal-opportunity question is not a personal fact: leave it blank "
    "and set grounded to true. Skip file fields. "
    "Set grounded to false when a personal fact is missing from the profile, CV, approved answers, or saved form facts. "
    "Reuse saved form facts when the question matches."
)


class SalaryRange(BaseModel):
    low: int
    high: int
    currency: str
    period: Literal["year", "month", "hour"]
    figure: int = Field(description="The figure to put on the form, inside the range")
    sources: list[str] = Field(description="URLs the range came from")


class FieldAnswer(BaseModel):
    field_id: str
    value: str
    source: Literal["profile", "cv", "posting", "industry", "salary_range", "approved"]
    grounded: bool


class FormAnswers(BaseModel):
    answers: list[FieldAnswer]


async def salary_range(deps: Deps, state: CaseState) -> SalaryRange:
    posting = state["posting"]
    filters = state.get("filters", {})
    task = (
        f"Find the published salary range for a {posting.get('title')} with {filters.get('skill') or 'this'} "
        f"skills in {filters.get('region') or posting.get('location') or 'the posting region'}. "
        f"Arrangement: {filters.get('arrangement') or 'any'}. Use salary surveys, job boards, and pay sites. "
        "Pick a figure in the upper half of the range."
    )
    return await deps.research(deps.model, task, SalaryRange)


async def answer_fields(
    deps: Deps,
    store: BaseStore,
    state: CaseState,
    fields: list[dict[str, Any]],
    salary: SalaryRange | None = None,
    errors: list[str] | None = None,
) -> tuple[list[dict[str, Any]], SalaryRange | None]:
    application = state.get("application") or {}
    profile = await read_profile(store)
    approved_lines = [
        f"- {field['id']}: {approved_value(application, field['id'])}"
        for field in fields
        if approved_value(application, field["id"])
    ]
    saved_lines = [
        f"- {field.get('label')}: {profile_answer(profile, field.get('label') or '')}"
        for field in fields
        if profile_answer(profile, field.get("label") or "")
    ]
    user = (
        f"Form fields:\n{json.dumps(fields, indent=1)}\n\nProfile:\n{await profile_context(store)}\n\n"
        f"Tailored CV:\n{html_to_text(state['cv']['cv_html'])}\n\nPosting:\n{posting_text(state['posting'])}\n\n"
        f"Approved answers for this case:\n{json.dumps(approved_lines) or 'none'}\n\n"
        f"Saved answers:\n{json.dumps(saved_lines) or 'none'}\n\n"
        f"Industry salary (proposal only, not approved): {salary.model_dump_json() if salary else 'none'}\n\n"
        f"Validation errors to correct: {json.dumps(errors or [])}"
    )
    answers = await ask(deps.model, FormAnswers, SYSTEM, user, LOW_EFFORT)
    return [a.model_dump() for a in answers.answers], salary