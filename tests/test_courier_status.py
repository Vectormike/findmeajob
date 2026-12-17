from findmeajob.agents.courier import run
from tests.conftest import FILTERS, POSTING, submit_through_gate
from tests.fakes import message


async def test_courier_records_stage_audit_on_mail(workflow, deps):
    await workflow.start("c1", POSTING, FILTERS)
    await submit_through_gate(workflow, "c1")
    state = {
        "case_id": "c1",
        "stage": "applied",
        "posting": POSTING,
        "event": {"type": "mail", "message": message("Interview", "Tuesday?")},
        "mail": [],
    }
    deps.model.mail.category = "interview_invite"
    update = await run(state, deps, workflow.store)
    assert update["stage"] == "interview"
    assert update["status_audit"][0]["to"] == "interview"