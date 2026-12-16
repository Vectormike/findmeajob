import json
import re
from pathlib import Path
from typing import Any, Literal

from langgraph.store.base import BaseStore
from pydantic import BaseModel, Field

from findmeajob.agents.deps import Deps
from findmeajob.audit import case_log
from findmeajob.events import broker
from findmeajob.llm import LOW_EFFORT, ask
from findmeajob.memory import now, profile_context, set_status
from findmeajob.state import CaseState, posting_text
from findmeajob.tools.browser import Blocked
from findmeajob.tools.chrome import FILL_TIMEOUT_SECONDS, NETWORK_HICCUPS
from findmeajob.tools.jobs.employer import AGGREGATORS
from findmeajob.tools.jobs.listing import html_to_text

SALARY_FIELD = re.compile(r"salary|compensation|pay|remuneration|expected", re.I)
REFERRAL = re.compile(
    r"friend|referral|someone else|how did you hear|hear about|diversity|equal opportunity|"
    r"gender|race|ethnic|veteran|disability|pronoun",
    re.I,
)
ESSAY = re.compile(
    r"describe|tell us about|walk us through|share an example|production incident|"
    r"challenge you faced|time when you",
    re.I,
)
SENSITIVE = re.compile(
    r"government.?id|passport|national id|driver.?s licence|driver.?s license|"
    r"social security|background check consent|right to work verification",
    re.I,
)
TRANSIENT = (
    "has been closed",
    "Target closed",
    "frame was detached",
    "Execution context was destroyed",
    *NETWORK_HICCUPS,
)
MAX_STEPS = 10
MAX_VALIDATION_RETRIES = 2

SYSTEM = (
    "You are Clerk. You answer every field of a job application form for the candidate, without asking them. "
    "Use the profile for personal facts, the tailored CV for experience, and the posting for role details. "
    "For salary, give the figure from the industry range provided, in the form's expected format. "
    "For market or role questions, answer from public industry knowledge. For behavioural questions, tell a "
    "profile story or the closest real experience from the CV; never invent events, skills, employers, or dates. "
    "For a select or radio field, the value must be one of its option labels. For a checkbox, answer yes or no. "
    "A field with examples has more options than listed: answer with the option you want, written like the "
    "examples. A country field whose examples carry dialling codes belongs to the phone number, so pick the "
    "phone number's country. "
    "Use YYYY-MM-DD for date fields unless the label explicitly requests another format. "
    "A referral, friend, how-did-you-hear, or equal-opportunity question is not a personal fact: leave it blank "
    "and set grounded to true. Skip file fields. Set grounded to false only when a personal fact the form asks "
    "for, such as the candidate's own name, email, phone, or work authorization, is absent from the profile. "
    "A personal fact the profile and CV clearly imply counts as present: for example, someone whose location, "
    "employers, and education are all outside the US, with no US ties, is not a US person. Ask only when the "
    "evidence is missing or mixed. "
    "The candidate's answers to past form questions are personal facts. Reuse one when it answers the same "
    "question; if it depends on the job's location, reuse it only when this job is in the same place."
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
    source: Literal["profile", "cv", "posting", "industry", "salary_range"]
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


async def answer(
    deps: Deps,
    store: BaseStore,
    state: CaseState,
    fields: list[dict[str, Any]],
    salary: SalaryRange | None = None,
    errors: list[str] | None = None,
) -> tuple[list[dict[str, Any]], SalaryRange | None]:
    if salary is None and any(SALARY_FIELD.search(field["label"]) for field in fields if field["type"] != "file"):
        salary = await salary_range(deps, state)
    user = (
        f"Form fields:\n{json.dumps(fields, indent=1)}\n\nProfile:\n{await profile_context(store)}\n\n"
        f"Tailored CV:\n{html_to_text(state['cv']['cv_html'])}\n\nPosting:\n{posting_text(state['posting'])}\n\n"
        f"Industry salary range: {salary.model_dump_json() if salary else 'not needed'}\n\n"
        f"Validation errors to correct: {json.dumps(errors or [])}"
    )
    answers = await ask(deps.model, FormAnswers, SYSTEM, user, LOW_EFFORT)
    return [a.model_dump() for a in answers.answers], salary


def needs_your_words(field: dict[str, Any]) -> bool:
    label = field.get("label") or ""
    if field["type"] == "file" or REFERRAL.search(label):
        return False
    if SENSITIVE.search(label):
        return True
    return field["type"] in ("textarea", "contenteditable") and bool(ESSAY.search(label))


def missing_facts(fields: list[dict[str, Any]], answers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    answered = {answer["field_id"]: answer for answer in answers}
    missing = []
    for field in fields:
        if not field.get("required") or field["type"] == "file" or REFERRAL.search(field["label"]):
            continue
        answer = answered.get(field["id"])
        if answer and answer.get("grounded"):
            continue
        options = [option["label"] for option in field.get("options", []) if option["label"]]
        missing.append({"question": field["label"], "options": options})
    return missing


def transient(error: Exception) -> bool:
    text = str(error)
    return any(token in text for token in TRANSIENT)


async def run(state: CaseState, deps: Deps, store: BaseStore) -> dict[str, Any]:
    case_id = state["case_id"]
    prior = state.get("application") or {}
    if prior.get("confirmation") and not prior.get("blocked"):
        case_log(case_id, "clerk", "idempotent_skip", url=prior.get("url", ""))
        return {"stage": "applied"}

    posting = state["posting"]
    url = posting.get("apply_url") or posting["url"]
    application: dict[str, Any] = {**prior, "url": url, "at": now(), "idempotency_key": case_id}
    case_log(case_id, "clerk", "start", url=url)
    if not deps.chrome:
        return {
            "application": {**application, "blocked": "chrome isn't set up, so clerk can't fill anything."},
            "stage": "blocked",
        }
    if not posting.get("apply_url"):
        employer = await deps.employer_apply_url(posting)
        if employer:
            url = application["url"] = employer
        elif posting.get("source") in AGGREGATORS:
            stuck = "this job board lists no apply link for the role. its posting says how to apply, so check it."
            return {"application": {**application, "blocked": stuck}, "stage": "blocked"}

    def notify(waiting: bool) -> None:
        broker.publish("captcha", case_id=state["case_id"], waiting=waiting)

    for attempt in (1, 2):
        try:
            async with deps.chrome.fill_form(url, state["case_id"], notify) as session:
                steps: list[dict[str, Any]] = []
                all_fields: list[dict[str, Any]] = []
                all_answers: list[dict[str, Any]] = []
                salary: SalaryRange | None = None
                repeats: dict[str, int] = {}
                validation_errors: list[str] = []
                validation_retries = 0
                for step_number in range(1, MAX_STEPS + 1):
                    fields = await session.fields()
                    signature = json.dumps([(field["type"], field["label"]) for field in fields])
                    repeats[signature] = repeats.get(signature, 0) + 1
                    if repeats[signature] > MAX_VALIDATION_RETRIES + 1:
                        raise Blocked("the form got stuck on the same step after multiple fixes.")

                    answers: list[dict[str, Any]] = []
                    if fields:
                        essays = [field["label"] for field in fields if needs_your_words(field) and field.get("required")]
                        if essays:
                            joined = ", ".join(essays)
                            raise Blocked(
                                f"the form needs your own words on: {joined}. add answers under Profile facts, then retry Clerk."
                            )
                        answers, salary = await answer(deps, store, state, fields, salary, validation_errors)
                        missing = missing_facts(fields, answers)
                        if missing:
                            application["missing"] = missing
                            joined = ", ".join(item["question"] for item in missing)
                            raise Blocked(f"your profile is missing {joined}. add it and retry, we don't invent stuff.")
                        proven = {
                            item["field_id"]: item["value"]
                            for item in answers
                            if item.get("grounded") and item["value"]
                        }
                        await session.fill(fields, proven, Path(state["cv"]["pdf"]))
                    outcome = await session.advance()
                    steps.append(
                        {
                            "number": step_number,
                            "fields": fields,
                            "answers": answers,
                            "outcome": outcome["status"],
                            "errors": outcome.get("errors", []),
                        }
                    )
                    if outcome["status"] == "validation":
                        validation_retries += 1
                        if validation_retries > MAX_VALIDATION_RETRIES:
                            raise Blocked("the form kept rejecting its answers: " + "; ".join(outcome["errors"])[:240])
                        validation_errors = outcome["errors"]
                        continue

                    validation_errors = []
                    validation_retries = 0
                    all_fields.extend(fields)
                    all_answers.extend(answers)
                    if outcome["status"] == "submitted":
                        application["confirmation"] = outcome["confirmation"]
                        proof = deps.data_dir / "applications" / f"{case_id}.jpg"
                        proof.parent.mkdir(parents=True, exist_ok=True)
                        try:
                            await session.screenshot(proof)
                            application["confirmation"] = {
                                **outcome["confirmation"],
                                "screenshot": str(proof),
                            }
                        except Exception as error:
                            case_log(case_id, "clerk", "screenshot_failed", error=str(error))
                        case_log(case_id, "clerk", "submitted", confirmation_url=outcome["confirmation"].get("url", ""))
                        break
                    if outcome["status"] == "unconfirmed":
                        raise Blocked("the form was sent, but the site did not show a reliable confirmation.")
                else:
                    raise Blocked(f"the application exceeded {MAX_STEPS} steps, so Clerk stopped safely.")
                application.update(
                    fields=all_fields,
                    answers=all_answers,
                    salary=salary.model_dump() if salary else None,
                    steps=steps,
                )
            break
        except Blocked as reason:
            case_log(case_id, "clerk", "blocked", reason=str(reason))
            await set_status(store, "chrome", True, f"Blocked on {url}")
            return {"application": {**application, "blocked": str(reason)}, "stage": "blocked"}
        except TimeoutError:
            stuck = f"the page stopped responding for {FILL_TIMEOUT_SECONDS // 60} minutes, so Clerk let go. retry it."
            await set_status(store, "chrome", False, stuck)
            return {"application": {**application, "blocked": stuck}, "stage": "blocked"}
        except Exception as error:
            if attempt == 1 and transient(error):
                continue
            await set_status(store, "chrome", False, f"chrome crashed out: {error}"[:300])
            return {"application": {**application, "blocked": f"chrome crashed out: {error}"}, "stage": "blocked"}
    await set_status(store, "chrome", True, f"Submitted {url}")
    case_log(case_id, "clerk", "done", url=url)
    return {"application": application, "stage": "applied"}
