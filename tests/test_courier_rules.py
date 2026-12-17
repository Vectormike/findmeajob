from findmeajob.courier_rules import classify_mail_heuristic


def test_acknowledgement_skips_llm():
    hit = classify_mail_heuristic("Application received", "Thanks for applying to Acme.")
    assert hit and hit["category"] == "acknowledgment"


def test_rejection_heuristic():
    hit = classify_mail_heuristic("Update", "Unfortunately we will not be moving forward.")
    assert hit and hit["category"] == "rejection" and hit["has_feedback"] is False


def test_unknown_mail_needs_model():
    assert classify_mail_heuristic("Hello", "Can you send your portfolio?") is None