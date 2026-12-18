import re
from typing import Any

POSTING_DESC_LIMIT = 6_000
CV_TEXT_LIMIT = 8_000
PAGE_TEXT_LIMIT = 10_000
MAIL_BODY_LIMIT = 4_000


def squash_ws(text: str) -> str:
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text or "")).strip()


def trim_text(text: str, limit: int) -> str:
    cleaned = squash_ws(text)
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 20].rstrip() + "\n…[trimmed]"


def trim_posting_description(description: str, *, limit: int = POSTING_DESC_LIMIT) -> str:
    return trim_text(description, limit)


def compact_fields(fields: list[dict[str, Any]]) -> list[dict[str, Any]]:
    compact = []
    for field in fields:
        options = field.get("options") or []
        compact.append(
            {
                "id": field.get("id"),
                "type": field.get("type"),
                "label": field.get("label"),
                "required": field.get("required", False),
                "options": [option.get("label") for option in options[:12] if option.get("label")],
            }
        )
    return compact