from findmeajob.clerk_queue import build_pending, candidate_fact, saved_form_answer


def test_profile_answer_matches_saved_facts():
    profile = {"form_facts": [{"question": "Expected salary", "answer": "90000", "job": ""}]}
    assert saved_form_answer(profile, "Expected salary") == "90000"
    assert candidate_fact({**profile, "name": "Ada"}, "Full name") == "Ada"


def test_salary_field_queues_without_profile_value():
    fields = [{"id": "f1", "type": "text", "label": "Expected salary", "required": True}]
    answers = [{"field_id": "f1", "value": "120000", "grounded": True, "source": "salary_range"}]
    pending = build_pending(fields, answers, {"form_facts": []}, {}, {}, salary_proposal={"figure": 120000, "currency": "EUR"})
    assert pending and pending[0]["kind"] == "salary"