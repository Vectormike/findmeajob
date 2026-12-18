from findmeajob.tools.jobs.apply_route import (
    classify_url,
    detect_email_in_text,
    parse_mailto,
    resolve_apply_target,
)


def test_classify_routes():
    assert classify_url("mailto:careers@acme.com") == "email"
    assert classify_url("https://docs.google.com/forms/d/e/abc/viewform") == "google_forms"
    assert classify_url("https://www.linkedin.com/jobs/view/123") == "linkedin_easy_apply"
    assert classify_url("https://boards.greenhouse.io/acme/jobs/1") == "browser"


def test_detect_email_in_description():
    assert detect_email_in_text("Send your CV to careers@acme.com by Friday.") == "careers@acme.com"


def test_parse_mailto():
    assert parse_mailto("mailto:jobs@example.com?subject=Role") == "jobs@example.com"


def test_enrich_does_not_copy_listing_page_into_apply_url():
    import asyncio

    from findmeajob.tools.jobs.apply_route import enrich_posting_apply_route

    posting = {
        "url": "https://www.myjobmag.com/job/backend",
        "apply_url": "",
        "description": "Node role.",
    }

    async def no_resolver(_posting):
        return None

    asyncio.run(enrich_posting_apply_route(posting, no_resolver))
    assert posting.get("apply_url", "") == ""


def test_resolve_email_route_from_description():
    posting = {
        "url": "https://board.example/jobs/1",
        "apply_url": "",
        "description": "Apply by emailing hiring@acme.com with your resume.",
    }
    url, route, email = resolve_apply_target(posting)
    assert route == "email"
    assert email == "hiring@acme.com"
    assert url.startswith("mailto:")