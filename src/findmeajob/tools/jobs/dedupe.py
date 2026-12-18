import re

from findmeajob.tools.jobs.apply_route import ats_direct_score
from findmeajob.tools.jobs.listing import Listing


def _company_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").lower())


def _title_key(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (text or "").strip().lower())


def job_dedupe_key(company: str, title: str) -> str:
    return f"{_company_key(company)}|{_title_key(title)}"


SOURCE_PRIORITY: dict[str, int] = {
    "link": 5,
    "remoteok": 10,
    "arbeitnow": 15,
    "remotive": 15,
    "jobicy": 15,
    "themuse": 20,
    "hirify": 25,
    "myjobmag": 30,
    "linkedin": 35,
}


def listing_quality(listing: Listing) -> tuple[int, int, int]:
    apply = listing.apply_url or listing.url
    ats = ats_direct_score(apply)
    source_rank = 100 - SOURCE_PRIORITY.get(listing.source, 50)
    desc = len(listing.description or "")
    return (ats, source_rank, desc)


def _merged_sources(left: Listing, right: Listing) -> list[str]:
    names = {left.source, right.source, *(left.alt_sources or []), *(right.alt_sources or [])}
    return sorted(name for name in names if name)


def prefer_listing(left: Listing, right: Listing) -> Listing:
    if listing_quality(right) > listing_quality(left):
        chosen, other = right, left
    else:
        chosen, other = left, right
    chosen_target = chosen.apply_url or chosen.url
    if other.apply_url and ats_direct_score(other.apply_url) > ats_direct_score(chosen_target):
        chosen = chosen.model_copy(update={"apply_url": other.apply_url})
    sources = _merged_sources(chosen, other)
    if len(sources) > 1:
        chosen = chosen.model_copy(update={"alt_sources": sources})
    return chosen


def dedupe_listings(listings: list[Listing]) -> list[Listing]:
    merged: dict[str, Listing] = {}
    for listing in listings:
        key = job_dedupe_key(listing.company, listing.title)
        existing = merged.get(key)
        merged[key] = prefer_listing(existing, listing) if existing else listing
    return list(merged.values())