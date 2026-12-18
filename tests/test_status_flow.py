from findmeajob.status_flow import TERMINAL_STAGES, transition_stage


def test_terminal_stages_are_not_overwritten():
    assert transition_stage("rejected", "interview_invite", needs_answer=False) is None
    assert transition_stage("closed", "offer", needs_answer=False) is None


def test_interview_invite_advances_applied_cases():
    assert transition_stage("applied", "interview_invite", needs_answer=False) == "interview"


def test_rejection_moves_in_progress_cases():
    assert transition_stage("in_conversation", "rejection", needs_answer=False) == "rejected"


def test_needs_answer_keeps_conversation_stage():
    assert transition_stage("applied", "recruiter_reply", needs_answer=True) == "in_conversation"


def test_offer_is_terminal_against_downgrades():
    assert transition_stage("offer", "acknowledgment", needs_answer=False) is None
    assert "rejected" in TERMINAL_STAGES