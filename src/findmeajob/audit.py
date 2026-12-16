import logging
import re
from typing import Any

log = logging.getLogger(__name__)

EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
PHONE = re.compile(r"\b\+?\d[\d\s().-]{8,}\d\b")


def redact(text: str) -> str:
    cleaned = EMAIL.sub("[email]", text)
    return PHONE.sub("[phone]", cleaned)


def case_log(case_id: str, agent: str, event: str, **fields: Any) -> None:
    parts = [f"case={case_id}", f"agent={agent}", f"event={event}"]
    for key, value in fields.items():
        if value is None:
            continue
        if isinstance(value, str):
            parts.append(f"{key}={redact(value)[:200]}")
        else:
            parts.append(f"{key}={value!r}")
    log.info("%s", " ".join(parts))