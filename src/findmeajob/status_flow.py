from typing import Any

TERMINAL_STAGES = frozenset({"closed", "declined", "skipped", "rejected"})
OFFER_STAGE = "offer"

CATEGORY_STAGE: dict[str, str] = {
    "acknowledgment": "acknowledged",
    "recruiter_reply": "in_conversation",
    "interview_invite": "interview",
    "scheduling": "interview",
    "technical_assessment": "assessment",
    "rejection": "rejected",
    "offer": "offer",
    "waiting_on_employer": "waiting_employer",
    "action_needed": "in_conversation",
    "feedback": "debriefed",
    "unrelated": "",
}

STAGE_RANK = {
    "new": 0,
    "judged": 1,
    "tailored": 2,
    "blocked": 2,
    "applied": 3,
    "acknowledged": 4,
    "in_conversation": 5,
    "waiting_employer": 5,
    "assessment": 6,
    "interview": 6,
    "debriefed": 7,
    "offer": 8,
    "rejected": 9,
    "closed": 10,
    "declined": 10,
    "skipped": 10,
}


def audit_entry(
    *,
    from_stage: str,
    to_stage: str,
    source: str,
    summary: str,
    at: str,
    mail_id: str = "",
) -> dict[str, Any]:
    return {
        "at": at,
        "from": from_stage,
        "to": to_stage,
        "source": source,
        "summary": summary[:300],
        "mail_id": mail_id,
    }


def transition_stage(current: str, category: str, *, needs_answer: bool) -> str | None:
    mapped = CATEGORY_STAGE.get(category, "")
    if not mapped:
        return None
    if current in TERMINAL_STAGES:
        return None
    if current == OFFER_STAGE and mapped != OFFER_STAGE:
        return None
    if mapped == "rejected":
        return "rejected"
    if needs_answer and category in ("recruiter_reply", "action_needed", "scheduling"):
        return "in_conversation"
    proposed = mapped
    if STAGE_RANK.get(proposed, 0) < STAGE_RANK.get(current, 0):
        return None
    return proposed