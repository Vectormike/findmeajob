from typing import Any, Literal

from langgraph.store.base import BaseStore
from pydantic import BaseModel

from findmeajob.agents.deps import Deps
from findmeajob.audit import case_log
from findmeajob.courier_rules import classify_mail_heuristic
from findmeajob.llm import agent_ask, usage_record_short_circuit
from findmeajob.memory import now
from findmeajob.prompt_text import trim_text
from findmeajob.state import CaseState
from findmeajob.status_flow import audit_entry, transition_stage

SYSTEM = (
    "You are Courier. You read one email about a job application and classify it. "
    "acknowledgment: automatic or human note that the application was received. "
    "recruiter_reply: a recruiter or hiring manager writing about next steps or asking something. "
    "interview_invite: an invitation to interview. scheduling: arranging or moving an interview time. "
    "technical_assessment: take-home test, HackerRank, coding challenge, or similar. "
    "waiting_on_employer: they are still reviewing, will get back, or no action needed from the candidate now. "
    "action_needed: the candidate must reply, upload something, or complete a clear next step soon. "
    "rejection: the application or interview did not succeed. offer: a job offer. "
    "feedback: comments on the candidate's interview or application. unrelated: none of these."
)

Category = Literal[
    "acknowledgment",
    "recruiter_reply",
    "interview_invite",
    "scheduling",
    "technical_assessment",
    "waiting_on_employer",
    "action_needed",
    "rejection",
    "offer",
    "feedback",
    "unrelated",
]


class MailRead(BaseModel):
    category: Category
    summary: str
    needs_answer: bool
    has_feedback: bool
    interview_time: str = ""


async def run(state: CaseState, deps: Deps, store: BaseStore) -> dict[str, Any]:
    message = state["event"]["message"]
    case_id = state["case_id"]
    body = trim_text(message.get("body", ""), 4_000)
    heuristic = classify_mail_heuristic(message.get("subject", ""), body)
    usage: list[dict[str, Any]] = []
    if heuristic:
        read = MailRead(**heuristic)
        usage.append(usage_record_short_circuit("courier", "heuristic"))
    else:
        read, record = await agent_ask(
            deps,
            "courier",
            MailRead,
            SYSTEM,
            f"Application: {state['posting'].get('title')} at {state['posting'].get('company')}\n\n"
            f"From: {message['from']}\nSubject: {message['subject']}\nDate: {message['date']}\n\n{body}",
            case_id=case_id,
        )
        usage.append(record)
    current = state.get("stage", "")
    target = transition_stage(current, read.category, needs_answer=read.needs_answer)
    mail_item = {**message, **read.model_dump()}
    update: dict[str, Any] = {"mail": [mail_item], "llm_usage": usage}
    if target:
        update["stage"] = target
        update["status_audit"] = [
            audit_entry(
                from_stage=current,
                to_stage=target,
                source="courier",
                summary=read.summary,
                at=now(),
                mail_id=message.get("id", ""),
            )
        ]
        case_log(
            case_id,
            "courier",
            "stage_transition",
            from_stage=current,
            to_stage=target,
            category=read.category,
        )
    else:
        case_log(
            case_id,
            "courier",
            "stage_unchanged",
            stage=current,
            category=read.category,
        )
    return update


def route(state: CaseState) -> str:
    mail = state["mail"][-1]
    category = mail["category"]
    if category in ("interview_invite", "scheduling") and not state.get("brief"):
        return "brief"
    if category == "technical_assessment" and not state.get("brief"):
        return "brief"
    if category == "feedback" or (category == "rejection" and mail["has_feedback"]):
        return "critic"
    if mail["needs_answer"] and category not in ("acknowledgment", "rejection", "unrelated", "waiting_on_employer"):
        return "chaser"
    return "wait"