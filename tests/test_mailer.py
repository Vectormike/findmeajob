from findmeajob.agents import mailer

from tests.conftest import FILTERS, submit_through_gate

EMAIL_POSTING = {
    "source": "test",
    "title": "Backend Engineer",
    "company": "Acme",
    "url": "https://acme.example/jobs/1",
    "apply_route": "email",
    "apply_email": "careers@acme.com",
    "apply_url": "mailto:careers@acme.com",
    "description": "Node.js role.",
}


async def test_mailer_sends_after_gate(workflow, deps):
    await workflow.start("mail-case", EMAIL_POSTING, FILTERS)
    await submit_through_gate(workflow, "mail-case")
    case = await workflow.case("mail-case")
    assert case["stage"] == "applied"
    assert case["last_agent"] == "mailer"
    assert case["application"]["confirmation"]["channel"] == "email"
    assert deps.gmail.sent[0][0] == "careers@acme.com"
    assert deps.chrome.filled == {}
    assert await workflow.waiting("mail-case")


async def test_mailer_is_idempotent(workflow, deps, tmp_path):
    cv_pdf = tmp_path / "cv.pdf"
    cv_pdf.write_bytes(b"%PDF-1.4")
    state = {
        "case_id": "x",
        "posting": EMAIL_POSTING,
        "cv": {"cv_html": "<p>x</p>", "pdf": str(cv_pdf)},
        "application": {"confirmation": {"channel": "email", "message_id": "m1"}},
    }
    update = await mailer.run(state, deps, workflow.store)
    assert update["stage"] == "applied"
    assert deps.gmail.sent == []