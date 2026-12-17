import operator
from typing import Annotated, Any, TypedDict

OPEN_STAGES = (
    "applied",
    "acknowledged",
    "in_conversation",
    "waiting_employer",
    "assessment",
    "interview",
    "debriefed",
    "offer",
)
INBOX_STAGES = (*OPEN_STAGES, "blocked", "tailored", "declined", "rejected")
STAGE_GROUPS = {
    "needs_you": ("blocked", "tailored"),
    "applied": ("applied", "waiting_employer"),
    "acknowledged": ("acknowledged", "in_conversation"),
    "interview": ("interview", "assessment"),
    "debrief": ("debriefed", "rejected"),
}


class CaseState(TypedDict, total=False):
    case_id: str
    filters: dict[str, str]
    posting: dict[str, Any]
    stage: str
    last_agent: str
    fit: dict[str, Any]
    vet: dict[str, Any]
    cv: dict[str, Any]
    application: dict[str, Any]
    event: dict[str, Any]
    mail: Annotated[list[dict[str, Any]], operator.add]
    brief: dict[str, Any]
    debriefs: Annotated[list[dict[str, Any]], operator.add]
    draft: dict[str, Any] | None
    sent: Annotated[list[dict[str, Any]], operator.add]
    status_audit: Annotated[list[dict[str, Any]], operator.add]
    llm_usage: Annotated[list[dict[str, Any]], operator.add]


def posting_text(posting: dict[str, Any]) -> str:
    from findmeajob.prompt_text import trim_posting_description

    description = trim_posting_description(posting.get("description", "") or "")
    return (
        f"Title: {posting.get('title', '')}\nCompany: {posting.get('company', '')}\n"
        f"Location: {posting.get('location', '')}\nSalary: {posting.get('salary') or 'not stated'}\n"
        f"Posted: {posting.get('posted_at') or 'unknown'}\nURL: {posting.get('url', '')}\n\n"
        f"{description}"
    )
