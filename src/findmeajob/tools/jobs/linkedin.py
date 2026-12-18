import re
from datetime import UTC, datetime
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from findmeajob.tools.jobs.listing import Listing, html_to_text

GUEST_SEARCH = "https://www.linkedin.com/jobs-guest/jobs/api/seeMoreJobPostings/search"
MAX_RESULTS = 25


def _parse_cards(html: str) -> list[Listing]:
    soup = BeautifulSoup(html or "", "html.parser")
    listings: list[Listing] = []
    for card in soup.select("li"):
        link = card.select_one("a.base-card__full-link, a[href*='/jobs/view/']")
        if not link:
            continue
        href = link.get("href", "")
        url = urljoin("https://www.linkedin.com", href.split("?")[0])
        title_el = card.select_one("h3, .base-search-card__title")
        company_el = card.select_one("h4, .base-search-card__subtitle, .hidden-nested-link")
        location_el = card.select_one(".job-search-card__location, .base-search-card__metadata")
        title = title_el.get_text(strip=True) if title_el else link.get_text(strip=True)
        company = company_el.get_text(strip=True) if company_el else ""
        location = location_el.get_text(strip=True) if location_el else ""
        job_id = ""
        match = re.search(r"(\d{8,})", url)
        if match:
            job_id = match.group(1)
        snippet_el = card.select_one(".base-search-card__snippet, .job-search-card__snippet")
        description = snippet_el.get_text(" ", strip=True) if snippet_el else ""
        listings.append(
            Listing(
                source="linkedin",
                title=title,
                company=company,
                url=url,
                apply_url=url,
                apply_route="linkedin_easy_apply",
                location=location,
                description=description,
                remote=any(word in location.lower() for word in ("remote", "work from home")),
                tags=[f"linkedin:{job_id}"] if job_id else [],
            )
        )
    return listings


async def linkedin_jobs(client, skill: str) -> list[Listing]:
    params = {
        "keywords": skill,
        "location": "Worldwide",
        "f_WT": "2",
        "start": "0",
    }
    response = await client.get(GUEST_SEARCH, params=params)
    response.raise_for_status()
    found = _parse_cards(response.text)
    return found[:MAX_RESULTS]