from pathlib import Path
from typing import Any

from langgraph.store.base import BaseStore
from pydantic import BaseModel, Field

from findmeajob.agents.deps import Deps
from findmeajob.audit import case_log
from findmeajob.blocked import blocked, blocked_message
from findmeajob.llm import agent_ask
from findmeajob.memory import OUTBOUND, now, profile_context, read_profile
from findmeajob.state import CaseState, posting_text
from findmeajob.tools.jobs.apply_route import parse_mailto, resolve_apply_target
from findmeajob.tools.jobs.listing import html_to_text

SYSTEM = (
    "You write a short job application email for the candidate. Use only facts from the profile, tailored CV, "
    "and posting. No invented experience. Keep it under 180 words. Professional, direct tone. "
    "Subject line should name the role and company."
)


class ApplicationEmail(BaseModel):
    subject: str = Field(max_length=200)
    body: str = Field(max_length=4000)


async def run(state: CaseState, deps: Deps, store: BaseStore) -> dict[str, Any]:
    case_id = state["case_id"]
    prior = state.get("application") or {}
    if prior.get("confirmation") and not prior.get("blocked"):
        case_log(case_id, "mailer", "idempotent_skip")
        return {"stage": "applied"}

    stored = await store.aget(OUTBOUND, case_id)
    if stored and stored.value.get("message_id"):
        confirmation = stored.value
        case_log(case_id, "mailer", "outbound_recovered", message_id=confirmation.get("message_id", ""))
        return {
            "application": {**prior, "confirmation": confirmation, "apply_route": "email"},
            "stage": "applied",
        }
    if stored and stored.value.get("status") == "sending":
        reason = blocked(
            "email_send_failed",
            detail="A previous email send may have gone out. Check Gmail, then retry or close this case.",
            waiting_on="user",
        )
        return {
            "application": {**prior, "blocked": blocked_message(reason), "blocked_reason": reason},
            "stage": "blocked",
        }

    posting = state["posting"]
    _, route, email = resolve_apply_target(posting)
    if route != "email":
        reason = blocked("apply_route_missing", detail="This case is not an email application route.")
        return {
            "application": {**prior, "blocked": blocked_message(reason), "blocked_reason": reason},
            "stage": "blocked",
        }
    recipient = posting.get("apply_email") or email or parse_mailto(posting.get("apply_url") or "")
    if not recipient:
        reason = blocked("apply_route_missing", detail="No careers or HR email was found for this role.")
        return {
            "application": {**prior, "blocked": blocked_message(reason), "blocked_reason": reason},
            "stage": "blocked",
        }
    if not deps.gmail:
        reason = blocked("gmail_unavailable", detail="Gmail is not connected, so the application email cannot be sent.")
        return {
            "application": {**prior, "blocked": blocked_message(reason), "blocked_reason": reason},
            "stage": "blocked",
        }

    profile = await read_profile(store)
    cv_pdf = Path((state.get("cv") or {}).get("pdf", ""))
    if not cv_pdf.exists():
        reason = blocked("chrome_unavailable", detail="Tailor has not produced a CV PDF yet.")
        return {
            "application": {**prior, "blocked": blocked_message(reason), "blocked_reason": reason},
            "stage": "blocked",
        }

    application: dict[str, Any] = {
        **prior,
        "url": posting.get("apply_url") or f"mailto:{recipient}",
        "apply_route": "email",
        "at": now(),
        "idempotency_key": case_id,
        "recipient": recipient,
    }
    case_log(case_id, "mailer", "draft", recipient=recipient)

    draft, usage = await agent_ask(
        deps,
        "mailer",
        ApplicationEmail,
        SYSTEM,
        f"Profile:\n{await profile_context(store)}\n\n"
        f"Tailored CV:\n{html_to_text(state['cv']['cv_html'])}\n\n"
        f"Posting:\n{posting_text(posting)}\n\n"
        f"Send to: {recipient}",
        case_id=case_id,
    )
    await store.aput(
        OUTBOUND,
        case_id,
        {"status": "sending", "recipient": recipient, "subject": draft.subject, "at": now()},
    )
    try:
        message_id = await deps.gmail.send_mail(
            recipient,
            draft.subject,
            draft.body,
            thread_id="",
            in_reply_to="",
            attachment_path=cv_pdf,
            attachment_name=f"{profile.get('name') or 'cv'}-cv.pdf".replace(" ", "-"),
        )
    except Exception as error:
        await store.adelete(OUTBOUND, case_id)
        reason = blocked("email_send_failed", detail=f"Gmail could not send the application: {error}"[:280])
        case_log(case_id, "mailer", "send_failed", error=str(error))
        return {
            "application": {**application, "blocked": blocked_message(reason), "blocked_reason": reason},
            "stage": "blocked",
            "llm_usage": [usage],
        }

    confirmation = {
        "channel": "email",
        "message_id": message_id,
        "thread_id": message_id,
        "to": recipient,
        "subject": draft.subject,
        "confirmed": "yes",
    }
    application["confirmation"] = confirmation
    await store.aput(OUTBOUND, case_id, confirmation)
    application.pop("blocked", None)
    application.pop("blocked_reason", None)
    case_log(case_id, "mailer", "sent", message_id=message_id)
    return {"application": application, "stage": "applied", "llm_usage": [usage]}