from typing import Any

TEMPLATES: dict[str, str] = {
    "T-CONFIRMED": "Your appointment with {doctor} on {date} at {time} is confirmed. Your reference is {ref}.",
    "T-RECOVERED-CONFIRMED": "Welcome back, {name}. Your call was cut off. I checked with the hospital and your appointment with {doctor} on {date} at {time} is confirmed.",
    "T-RECOVERED-RESUME": "Welcome back. Your call was cut off before the booking was finished. Nothing has been booked yet. Shall I continue with {doctor} on {date} at {time}?",
    "T-ALREADY-BOOKED": "You already have this appointment: {doctor} on {date} at {time}. I have not booked it again.",
    "T-SERVICE-DOWN": "I could not reach the hospital booking system just now. Your request is saved, but it is not booked yet. I will keep trying and tell you as soon as it is confirmed.",
    "T-SLOT-TAKEN": "Sorry, that time was booked by another patient just a moment ago. Nothing has been booked for you yet. Let me offer you the nearest free times.",
    "T-SLOT-UNAVAILABLE": "That time cannot be booked. Nothing has been booked for you yet. Let me find you another time.",
    "T-PENDING-VERIFY": "I am still checking whether your booking went through. I will only confirm it once the hospital has.",
    "T-LATE-CONFIRMED": "Good news: your appointment with {doctor} on {date} at {time} is now confirmed.",
    "T-REPORT-PENDING": "Your {test} report is not ready yet. I have saved your follow-up request and will contact you when it is ready.",
    "T-REPORT-STATUS-PENDING": "Your {test} report is not ready yet.",
    "T-REPORT-READY": "Your {test} report is ready. Would you like to book a follow-up with {doctor}?",
    "T-ESCALATION": "What you describe may need urgent attention. I am connecting you with a member of our medical staff now. I cannot assess symptoms. If you feel unsafe or it gets worse, call the emergency number 112 right away.",
    "T-HUMAN-REVIEW": "I have passed your request to our staff and they will contact you. I have not completed it myself.",
    "T-ACCESS-DENIED": "I cannot share details until I confirm who is calling. Let us verify your identity first.",
}

PATIENT_STATE_LABELS: dict[str, str] = {
    "NEW": "Getting started",
    "REGISTERED": "You are registered",
    "APPOINTMENT_REQUESTED": "We have your appointment request",
    "APPOINTMENT_PROCESSING": "We are booking your appointment",
    "PENDING_VERIFICATION": "We are checking with the hospital. We will confirm once they have",
    "SERVICE_UNAVAILABLE": "Your request is saved. We will keep trying and tell you",
    "INTERRUPTED": "Your call was cut off. Your progress is saved",
    "RECOVERY_IN_PROGRESS": "Checking your progress",
    "RECOVERED": "You are back on track",
    "APPOINTMENT_CONFIRMED": "Appointment confirmed",
    "VISIT_COMPLETED": "Visit completed",
    "REPORT_PENDING": "Waiting for your report",
    "REPORT_READY": "Your report is ready. You can book a follow-up",
    "FOLLOW_UP_PENDING": "Your report is ready. You can book a follow-up",
    "FOLLOW_UP_SCHEDULED": "Follow-up confirmed",
    "ESCALATED": "A staff member is helping you now",
    "HUMAN_REVIEW_REQUIRED": "Our staff will contact you",
    "CANCELLED": "Journey cancelled",
}

CONFIRMATION_TEMPLATES: frozenset[str] = frozenset({
    "T-CONFIRMED",
    "T-RECOVERED-CONFIRMED",
    "T-LATE-CONFIRMED",
    "T-ALREADY-BOOKED",
})


def render_template(template_id: str, facts: dict[str, Any] | None = None) -> str:
    tpl = TEMPLATES[template_id]
    safe_facts = {
        "doctor": "your doctor",
        "date": "the selected date",
        "time": "the selected time",
        "ref": "",
        "name": "there",
        "test": "lab",
        **(facts or {}),
    }
    return tpl.format(**safe_facts)
