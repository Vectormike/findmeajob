import re
from typing import Any, Literal

from findmeajob.tools.jobs.listing import normalize_region, place_terms

SALARY_FIELD = re.compile(r"salary|compensation|pay|remuneration|expected.{0,12}rate|hourly", re.I)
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
    r"social security|background check consent|right to work verification|"
    r"i consent|data processing consent",
    re.I,
)
LOCATION_VERIFY = re.compile(
    r"confirm.{0,20}location|location.{0,20}match|reside in|currently located|"
    r"legal address|permanent address",
    re.I,
)

QueueKind = Literal["salary", "narrative", "sensitive", "location", "fact"]


def _norm_question(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def saved_form_answer(profile: dict[str, Any], question: str) -> str | None:
    wanted = _norm_question(question)
    if not wanted:
        return None
    for fact in profile.get("form_facts", []):
        if _norm_question(fact.get("question", "")) == wanted:
            return (fact.get("answer") or "").strip() or None
        if wanted in _norm_question(fact.get("question", "")) or _norm_question(fact.get("question", "")) in wanted:
            return (fact.get("answer") or "").strip() or None
    return None


def candidate_fact(profile: dict[str, Any], question: str) -> str | None:
    wanted = _norm_question(question)
    if not wanted:
        return None
    if re.search(r"\b(full name|your name|legal name)\b", wanted) and profile.get("name"):
        return profile["name"].strip()
    if re.search(r"\b(your email|email address|e-mail address)\b", wanted) and profile.get("email"):
        return profile["email"].strip()
    if re.search(r"\b(phone number|mobile number|your phone)\b", wanted) and profile.get("phone"):
        return profile["phone"].strip()
    if re.search(r"\b(your location|current location|city)\b", wanted) and profile.get("location"):
        return profile["location"].strip()
    return saved_form_answer(profile, question)


def profile_answer(profile: dict[str, Any], question: str) -> str | None:
    return saved_form_answer(profile, question)


def approved_value(application: dict[str, Any], field_id: str) -> str | None:
    approved = application.get("approved_answers") or {}
    value = approved.get(field_id)
    return str(value).strip() if value else None


def field_kind(field: dict[str, Any]) -> QueueKind | None:
    label = field.get("label") or ""
    if field["type"] == "file" or REFERRAL.search(label):
        return None
    if SALARY_FIELD.search(label):
        return "salary"
    if SENSITIVE.search(label):
        return "sensitive"
    if LOCATION_VERIFY.search(label):
        return "location"
    if field["type"] in ("textarea", "contenteditable") and ESSAY.search(label):
        return "narrative"
    return None


def location_mismatch(profile: dict[str, Any], posting: dict[str, Any], label: str) -> bool:
    if not LOCATION_VERIFY.search(label):
        return False
    loc = (profile.get("location") or "").lower()
    if not loc:
        return False
    job_place = (posting.get("location") or "").lower()
    if not job_place:
        return False
    candidate = {token for token in re.findall(r"[\w-]+", loc)}
    for term in place_terms(normalize_region(loc)):
        candidate.add(term.lower())
    job_tokens = set(re.findall(r"[\w-]+", job_place))
    return bool(job_tokens) and not (candidate & job_tokens)


def build_pending(
    fields: list[dict[str, Any]],
    answers: list[dict[str, Any]],
    profile: dict[str, Any],
    posting: dict[str, Any],
    application: dict[str, Any],
    *,
    salary_proposal: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    answered = {item["field_id"]: item for item in answers}
    pending: list[dict[str, Any]] = []
    for field in fields:
        if not field.get("required"):
            continue
        field_id = field["id"]
        label = field.get("label") or field_id
        if approved_value(application, field_id):
            continue
        saved = profile_answer(profile, label)
        if saved:
            continue
        kind = field_kind(field)
        answer = answered.get(field_id)
        options = [option["label"] for option in field.get("options", []) if option["label"]]

        if kind == "salary":
            if salary_proposal:
                pending.append(
                    {
                        "field_id": field_id,
                        "question": label,
                        "kind": "salary",
                        "reason_code": "salary_not_approved",
                        "proposed": str(salary_proposal.get("figure", "")),
                        "proposal_detail": salary_proposal,
                        "options": options,
                    }
                )
            else:
                pending.append(
                    {
                        "field_id": field_id,
                        "question": label,
                        "kind": "salary",
                        "reason_code": "salary_missing",
                        "proposed": "",
                        "options": options,
                    }
                )
            continue

        if kind in ("narrative", "sensitive") or (kind == "location" and location_mismatch(profile, posting, label)):
            code = f"{kind}_approval"
            pending.append(
                {
                    "field_id": field_id,
                    "question": label,
                    "kind": kind or "fact",
                    "reason_code": code,
                    "proposed": (answer or {}).get("value", ""),
                    "options": options,
                }
            )
            continue

        if answer and not answer.get("grounded") and not REFERRAL.search(label):
            pending.append(
                {
                    "field_id": field_id,
                    "question": label,
                    "kind": "fact",
                    "reason_code": "ungrounded_answer",
                    "proposed": answer.get("value", ""),
                    "options": options,
                }
            )
    return pending