from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from findmeajob.agents.research import research
from findmeajob.config import Settings, get_settings
from findmeajob.tools.jobs.employer import employer_apply_url
from findmeajob.tools.jobs.logos import company_logo
from findmeajob.tools.web import fetch_page, link_fetch


@dataclass
class Deps:
    model: Any
    data_dir: Path
    settings: Settings | None = None

    def __post_init__(self) -> None:
        if self.settings is None:
            self.settings = get_settings()
    chrome: Any = None
    gmail: Any = None
    research: Callable[..., Awaitable[Any]] = research
    fetch_page: Callable[[str], Awaitable[dict[str, str]]] = fetch_page
    link_fetch: Callable[[str, str], Awaitable[Any]] = link_fetch
    employer_apply_url: Callable[[dict[str, Any]], Awaitable[str | None]] = employer_apply_url
    company_logo: Callable[[dict[str, Any]], Awaitable[str]] = company_logo
