from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class EmailAccount(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: int
    from_email: str | None = None
    from_name: str | None = None
    warmup_details: dict | None = None
    is_smtp_success: bool | None = None
    is_imap_success: bool | None = None


class WarmupStats(BaseModel):
    model_config = ConfigDict(extra="allow")

    sent_count: int = 0
    spam_count: int = 0
    inbox_count: int = 0
    warmup_email_received_count: int = 0
    stats_by_date: list[dict] = Field(default_factory=list)


class CampaignAnalytics(BaseModel):
    model_config = ConfigDict(extra="allow")

    sent_count: int = 0
    bounce_count: int = 0
    reply_count: int = 0
    unsubscribed_count: int = 0


class SequenceStep(BaseModel):
    """Local representation of a single sequence step."""

    step_number: int
    delay_days: int
    subject: str
    body: str

    def to_smartlead(self) -> dict:
        return {
            "seq_number": self.step_number,
            "seq_delay_details": {"delay_in_days": self.delay_days},
            "variant_distribution_type": "MANUAL_EQUAL",
            "seq_variants": [
                {
                    "subject": self.subject,
                    "email_body": self.body,
                    "variant_label": "A",
                }
            ],
        }


class LeadPayload(BaseModel):
    """Lead shape expected by POST /campaigns/{id}/leads."""

    email: str
    first_name: str | None = None
    last_name: str | None = None
    company_name: str | None = None
    company_url: str | None = None
    custom_fields: dict = Field(default_factory=dict)


class ReplyEvent(BaseModel):
    model_config = ConfigDict(extra="allow")

    event_type: str = "REPLY"
    campaign_id: int
    lead_id: int
    message_id: str | None = None
    from_email: str | None = None
    subject: str | None = None
    body: str | None = None


class ThreadMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str
    subject: str | None = None
    email_body: str | None = None
    time: str | None = None
    email_message_id: str | None = None
    stats_id: str | None = None
