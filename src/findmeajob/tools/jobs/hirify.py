from findmeajob.tools.jobs.listing import Listing, html_to_text

API_BASE = "https://api.hirify.me/api/agent"


async def hirify_healthcheck(client, api_key: str) -> str:
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    payload = {"query": "engineer", "limit": 1}
    response = await client.post(f"{API_BASE}/vacancies/search", json=payload, headers=headers, timeout=20)
    response.raise_for_status()
    return "Hirify API accepted the key."


async def hirify_jobs(client, skill: str, api_key: str) -> list[Listing]:
    if not api_key:
        return []
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    payload = {"query": skill, "limit": 50}
    response = await client.post(f"{API_BASE}/vacancies/search", json=payload, headers=headers, timeout=20)
    response.raise_for_status()
    data = response.json()
    items = data if isinstance(data, list) else data.get("vacancies") or data.get("results") or data.get("items") or []
    listings: list[Listing] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        title = item.get("title") or item.get("name") or ""
        company = item.get("company") or item.get("company_name") or item.get("employer") or ""
        slug = item.get("slug") or item.get("id") or ""
        url = item.get("url") or item.get("link") or (f"https://hirify.me/jobs/{slug}" if slug else "")
        apply_url = item.get("apply_url") or item.get("application_url") or ""
        location = item.get("location") or item.get("geo") or ""
        description = html_to_text(item.get("description") or item.get("text") or "")
        salary = item.get("salary") or item.get("salary_range") or ""
        if isinstance(salary, dict):
            salary = f"{salary.get('min', '')}-{salary.get('max', '')} {salary.get('currency', '')}".strip()
        listings.append(
            Listing(
                source="hirify",
                title=str(title),
                company=str(company),
                url=str(url),
                apply_url=str(apply_url),
                location=str(location),
                description=description,
                remote=bool(item.get("remote")) or "remote" in str(location).lower(),
                salary=str(salary),
                posted_at=str(item.get("published_at") or item.get("posted_at") or "")[:10],
                tags=[str(tag) for tag in (item.get("tags") or item.get("skills") or []) if tag],
            )
        )
    return listings