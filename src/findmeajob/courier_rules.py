import re
from typing import Any

ACK = re.compile(r"received your application|application has been received|thanks for applying", re.I)
REJECT = re.compile(r"not (?:be )?moving forward|unfortunately|regret to inform|other candidates|position has been filled", re.I)
INTERVIEW = re.compile(r"interview|phone screen|meet (?:with )?the team|schedule a (?:call|chat)", re.I)
SCHEDULE = re.compile(r"reschedul|new time|calendar invite|when are you available", re.I)
ASSESS = re.compile(r"hackerrank|codility|take-?home|technical assessment|coding challenge", re.I)
OFFER = re.compile(r"offer letter|pleased to offer|extend an offer", re.I)
WAIT = re.compile(r"still reviewing|under review|get back to you|in due course", re.I)


def classify_mail_heuristic(subject: str, body: str) -> dict[str, Any] | None:
    text = f"{subject}\n{body}"
    if OFFER.search(text):
        return {
            "category": "offer",
            "summary": "Offer or offer-stage email.",
            "needs_answer": False,
            "has_feedback": False,
        }
    if REJECT.search(text):
        return {
            "category": "rejection",
            "summary": "Rejection or closure email.",
            "needs_answer": False,
            "has_feedback": "feedback" in text.lower(),
        }
    if ASSESS.search(text):
        return {
            "category": "technical_assessment",
            "summary": "Technical assessment or take-home request.",
            "needs_answer": True,
            "has_feedback": False,
        }
    if SCHEDULE.search(text):
        return {
            "category": "scheduling",
            "summary": "Scheduling or rescheduling message.",
            "needs_answer": True,
            "has_feedback": False,
        }
    if INTERVIEW.search(text):
        return {
            "category": "interview_invite",
            "summary": "Interview invitation.",
            "needs_answer": False,
            "has_feedback": False,
        }
    if ACK.search(text):
        return {
            "category": "acknowledgment",
            "summary": "Application acknowledgement.",
            "needs_answer": False,
            "has_feedback": False,
        }
    if WAIT.search(text):
        return {
            "category": "waiting_on_employer",
            "summary": "Employer still reviewing.",
            "needs_answer": False,
            "has_feedback": False,
        }
    return None