import json
from pathlib import Path
from typing import Any

from langgraph.store.base import BaseStore
from findmeajob.agents.deps import Deps
from findmeajob.audit import case_log
from findmeajob.blocked import blocked, blocked_message
from findmeajob.clerk_queue import (
    SALARY_FIELD,
    approved_value,
    build_pending,
    candidate_fact,
    saved_form_answer,
)
from findmeajob.events import broker
from findmeajob.memory import now, profile_context, read_profile, set_status
from findmeajob.state import CaseState, posting_text
from findmeajob.tools.browser import Blocked
from findmeajob.tools.browser_linkedin import ensure_easy_apply, linkedin_auth_required
from findmeajob.tools.chrome import FILL_TIMEOUT_SECONDS, NETWORK_HICCUPS
from findmeajob.tools.jobs.employer import AGGREGATORS
from findmeajob.tools.jobs.listing import html_to_text

from findmeajob.agents.clerk_models import SalaryRange, answer_fields, salary_range

# Re-export for tests importing from clerk.
from findmeajob.agents.clerk_models import FieldAnswer, FormAnswers  # noqa: F401

TRANSIENT = (
    "has been closed",
    "Target closed",
    "frame was detached",
    "Execution context was destroyed",
    *NETWORK_HICCUPS,
)
MAX_STEPS = 10
MAX_VALIDATION_RETRIES = 2


def transient(error: Exception) -> bool:
    text = str(error)
    return any(token in text for token in TRANSIENT)


def merge_fill_values(
    fields: list[dict[str, Any]],
    answers: list[dict[str, Any]],
    profile: dict[str, Any],
    application: dict[str, Any],
) -> dict[str, str]:
    proven: dict[str, str] = {}
    for field in fields:
        field_id = field["id"]
        approved = approved_value(application, field_id)
        if approved:
            proven[field_id] = approved
            continue
        saved = candidate_fact(profile, field.get("label") or "")
        if saved:
            proven[field_id] = saved
    for item in answers:
        if item.get("grounded") and item.get("value"):
            proven[item["field_id"]] = item["value"]
    return proven


def pause_for_approvals(
    application: dict[str, Any],
    pending: list[dict[str, Any]],
    *,
    step_number: int,
    fields: list[dict[str, Any]],
) -> dict[str, Any]:
    application["pending_approvals"] = pending
    application["checkpoint"] = {
        "step": step_number,
        "field_labels": [field.get("label") for field in fields],
    }
    reason = blocked(
        "clerk_approval_queue",
        detail=f"Clerk needs your approval on {len(pending)} question(s) before submitting.",
        waiting_on="user",
    )
    return {
        "application": {
            **application,
            "blocked": blocked_message(reason),
            "blocked_reason": reason,
        },
        "stage": "blocked",
    }


async def save_proof(session: Any, deps: Deps, case_id: str, confirmation: dict[str, str]) -> dict[str, str]:
    proof = deps.data_dir / "applications" / f"{case_id}.jpg"
    try:
        proof.parent.mkdir(parents=True, exist_ok=True)
        await session.screenshot(proof)
        return {**confirmation, "screenshot": str(proof)}
    except Exception as error:
        case_log(case_id, "clerk", "screenshot_failed", error=str(error))
        return confirmation


async def run(state: CaseState, deps: Deps, store: BaseStore) -> dict[str, Any]:
    case_id = state["case_id"]
    llm_usage: list[dict[str, Any]] = []
    prior = state.get("application") or {}
    if prior.get("confirmation") and not prior.get("blocked"):
        case_log(case_id, "clerk", "idempotent_skip", url=prior.get("url", ""))
        return {"stage": "applied"}

    profile = await read_profile(store)
    posting = state["posting"]
    url = posting.get("apply_url") or posting["url"]
    application: dict[str, Any] = {
        **prior,
        "url": url,
        "at": now(),
        "idempotency_key": case_id,
        "approved_answers": prior.get("approved_answers") or {},
    }
    case_log(case_id, "clerk", "start", url=url)
    if not deps.chrome:
        reason = blocked("chrome_unavailable", detail="Chrome isn't set up, so Clerk can't fill anything.")
        return {
            "application": {**application, "blocked": blocked_message(reason), "blocked_reason": reason},
            "stage": "blocked",
        }
    posting_route = posting.get("apply_route") or ""
    if posting_route == "email":
        reason = blocked(
            "apply_route_missing",
            detail="This case uses email apply. Retry from the inbox after Tailor finishes.",
        )
        return {
            "application": {**application, "blocked": blocked_message(reason), "blocked_reason": reason},
            "stage": "blocked",
        }
    if not posting.get("apply_url"):
        employer = await deps.employer_apply_url(posting)
        if employer:
            url = application["url"] = employer
        elif posting.get("source") in AGGREGATORS:
            reason = blocked(
                "apply_route_missing",
                detail="This job board lists no apply link for the role. Check the posting for how to apply.",
            )
            return {
                "application": {**application, "blocked": blocked_message(reason), "blocked_reason": reason},
                "stage": "blocked",
            }

    def notify(waiting: bool) -> None:
        broker.publish("captcha", case_id=state["case_id"], waiting=waiting)

    for attempt in (1, 2):
        try:
            async with deps.chrome.fill_form(url, state["case_id"], notify) as session:
                if posting_route == "linkedin_easy_apply" or "linkedin.com" in url:
                    if await linkedin_auth_required(session.page):
                        reason = blocked(
                            "auth_required",
                            detail="LinkedIn needs you signed in on the Chrome profile. Sign in once, then retry Clerk.",
                            waiting_on="user",
                        )
                        raise Blocked(blocked_message(reason))
                    await ensure_easy_apply(session.page)
                steps: list[dict[str, Any]] = list(prior.get("steps") or [])
                all_fields: list[dict[str, Any]] = list(prior.get("fields") or [])
                all_answers: list[dict[str, Any]] = list(prior.get("answers") or [])
                salary: SalaryRange | None = None
                repeats: dict[str, int] = {}
                validation_errors: list[str] = []
                validation_retries = 0
                submitted = False
                for step_number in range(1, MAX_STEPS + 1):
                    fields = await session.fields()
                    signature = json.dumps([(field["type"], field["label"]) for field in fields])
                    repeats[signature] = repeats.get(signature, 0) + 1
                    if repeats[signature] > MAX_VALIDATION_RETRIES + 1:
                        reason = blocked("form_stuck", detail="The form got stuck on the same step after multiple fixes.")
                        raise Blocked(blocked_message(reason))

                    answers: list[dict[str, Any]] = []
                    salary_payload: dict[str, Any] | None = None
                    if fields:
                        needs_salary = any(
                            SALARY_FIELD.search(field["label"])
                            for field in fields
                            if field["type"] != "file"
                            and not approved_value(application, field["id"])
                            and not saved_form_answer(profile, field.get("label") or "")
                        )
                        if needs_salary:
                            salary = await salary_range(deps, state)
                            salary_payload = salary.model_dump()
                        answers, salary, step_usage = await answer_fields(
                            deps, store, state, fields, salary if needs_salary else None, validation_errors
                        )
                        llm_usage.extend(step_usage)
                        pending = build_pending(
                            fields, answers, profile, posting, application, salary_proposal=salary_payload
                        )
                        if pending:
                            application.update(fields=all_fields, answers=all_answers, steps=steps, salary=salary_payload)
                            return {
                                **pause_for_approvals(application, pending, step_number=step_number, fields=fields),
                                "llm_usage": llm_usage,
                            }
                        proven = merge_fill_values(fields, answers, profile, application)
                        if not proven and fields:
                            reason = blocked(
                                "missing_profile_facts",
                                detail="No grounded answers were available for the visible fields.",
                            )
                            raise Blocked(blocked_message(reason))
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
                            reason = blocked(
                                "form_validation",
                                detail="The form kept rejecting answers: " + "; ".join(outcome["errors"])[:240],
                            )
                            raise Blocked(blocked_message(reason))
                        validation_errors = outcome["errors"]
                        continue

                    validation_errors = []
                    validation_retries = 0
                    all_fields.extend(fields)
                    all_answers.extend(answers)
                    if outcome["status"] == "submitted":
                        confirmation = outcome["confirmation"]
                        application["confirmation"] = await save_proof(session, deps, case_id, confirmation)
                        case_log(case_id, "clerk", "submitted", confirmation_url=confirmation.get("url", ""))
                        submitted = True
                        break
                    if outcome["status"] == "unconfirmed":
                        reason = blocked(
                            "submit_unconfirmed",
                            detail="The form was sent, but the site did not show a reliable confirmation.",
                        )
                        raise Blocked(blocked_message(reason))
                else:
                    reason = blocked(
                        "form_too_long",
                        detail=f"The application exceeded {MAX_STEPS} steps, so Clerk stopped safely.",
                    )
                    raise Blocked(blocked_message(reason))
                if submitted:
                    application.update(
                        fields=all_fields,
                        answers=all_answers,
                        salary=salary.model_dump() if salary else application.get("salary"),
                        steps=steps,
                        pending_approvals=[],
                        checkpoint=None,
                    )
            break
        except Blocked as reason:
            text = str(reason)
            lowered = text.lower()
            if "auth_required" in lowered or "sign in" in lowered or "linkedin" in lowered and "sign" in lowered:
                code = "auth_required"
            elif "forms_upload_failed" in lowered or "quota" in lowered:
                code = "forms_upload_failed"
            elif "rate limit" in lowered:
                code = "rate_limited"
            elif "captcha" in lowered or "login" in lowered:
                code = "captcha_or_login"
            else:
                code = "form_stuck"
            block = blocked(code, detail=text, waiting_on="user")
            case_log(case_id, "clerk", "blocked", reason=text)
            await set_status(store, "chrome", True, f"Blocked on {url}")
            return {
                "application": {**application, "blocked": text, "blocked_reason": block},
                "stage": "blocked",
            }
        except TimeoutError:
            if application.get("confirmation"):
                case_log(case_id, "clerk", "proof_timeout_after_submit")
                application.update(pending_approvals=[], checkpoint=None)
                break
            detail = f"The page stopped responding for {FILL_TIMEOUT_SECONDS // 60} minutes, so Clerk let go. Retry it."
            reason = blocked("chrome_timeout", detail=detail, waiting_on="system")
            await set_status(store, "chrome", False, detail)
            return {
                "application": {**application, "blocked": detail, "blocked_reason": reason},
                "stage": "blocked",
            }
        except Exception as error:
            if attempt == 1 and transient(error):
                continue
            detail = f"Chrome crashed out: {error}"
            reason = blocked("chrome_crash", detail=detail[:300], waiting_on="system")
            await set_status(store, "chrome", False, detail[:300])
            return {
                "application": {**application, "blocked": detail[:300], "blocked_reason": reason},
                "stage": "blocked",
            }
    await set_status(store, "chrome", True, f"Submitted {url}")
    case_log(case_id, "clerk", "done", url=url)
    application.pop("blocked", None)
    application.pop("blocked_reason", None)
    return {"application": application, "stage": "applied", "llm_usage": llm_usage}