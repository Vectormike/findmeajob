import json
import re
from typing import Any, Literal

from langgraph.store.base import BaseStore
from pydantic import BaseModel, Field

from findmeajob.agents.deps import Deps
from findmeajob.clerk_queue import approved_value, candidate_fact, profile_answer
from findmeajob.llm import agent_ask, usage_record_short_circuit
from findmeajob.memory import profile_context, read_profile
from findmeajob.prompt_text import compact_fields, trim_posting_description, trim_text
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


def _deterministic_answers(
    fields: list[dict[str, Any]], profile: dict[str, Any], application: dict[str, Any]
) -> list[dict[str, Any]]:
    answers: list[dict[str, Any]] = []
    for field in fields:
        if field.get("type") == "file":
            continue
        field_id = field["id"]
        label = field.get("label") or ""
        approved = approved_value(application, field_id)
        value = approved or profile_answer(profile, label) or candidate_fact(profile, label)
        if not value or SALARY_FIELD.search(label):
            continue
        source: Literal["profile", "approved"] = "approved" if approved else "profile"
        answers.append({"field_id": field_id, "value": value, "source": source, "grounded": True})
    return answers


def _fields_for_llm(
    fields: list[dict[str, Any]], profile: dict[str, Any], application: dict[str, Any]
) -> list[dict[str, Any]]:
    need: list[dict[str, Any]] = []
    for field in fields:
        if field.get("type") == "file":
            continue
        field_id = field["id"]
        label = field.get("label") or ""
        if approved_value(application, field_id):
            continue
        if SALARY_FIELD.search(label):
            need.append(field)
            continue
        if profile_answer(profile, label):
            continue
        if field.get("type") in ("select", "radio", "combobox") or field.get("options"):
            need.append(field)
            continue
        if candidate_fact(profile, label):
            continue
        need.append(field)
    return need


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
) -> tuple[list[dict[str, Any]], SalaryRange | None, list[dict[str, Any]]]:
    application = state.get("application") or {}
    profile = await read_profile(store)
    case_id = state.get("case_id", "")
    deterministic = _deterministic_answers(fields, profile, application)
    to_answer = _fields_for_llm(fields, profile, application)
    usage_records: list[dict[str, Any]] = []
    if not to_answer and not errors:
        usage_records.append(usage_record_short_circuit("clerk", "deterministic_fields"))
        return deterministic, salary, usage_records
    posting = state["posting"]
    trimmed_posting = posting_text(
        {
            **posting,
            "description": trim_posting_description(posting.get("description", "") or ""),
        }
    )
    cv_snippet = trim_text(html_to_text(state["cv"]["cv_html"]), 4_000)
    user = (
        f"Form fields:\n{json.dumps(compact_fields(to_answer), indent=1)}\n\nProfile:\n{await profile_context(store)}\n\n"
        f"Tailored CV:\n{cv_snippet}\n\nPosting:\n{trimmed_posting}\n\n"
        f"Industry salary (proposal only, not approved): {salary.model_dump_json() if salary else 'none'}\n\n"
        f"Validation errors to correct: {json.dumps(errors or [])}"
    )
    answers, usage = await agent_ask(deps, "clerk", FormAnswers, SYSTEM, user, case_id=case_id)
    usage_records.append(usage)
    merged = {a["field_id"]: a for a in deterministic}
    for answer in answers.answers:
        merged[answer.field_id] = answer.model_dump()
    return list(merged.values()), salary, usage_records