from pydantic import BaseModel


class FollowUpRequestIn(BaseModel):
    report_id: str
    doctor_id: str
    test_name: str | None = None


class ReportReadyWebhookIn(BaseModel):
    event_id: str
    report_id: str
    status: str
