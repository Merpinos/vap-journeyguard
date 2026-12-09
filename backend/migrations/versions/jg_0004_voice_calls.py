"""Voice call records: transcript, live-board view and conversation state of every AI receptionist call.

Calls used to live only in API memory, so a restart emptied the staff Live Calls panel and cut every call
in progress back to an unidentified caller. Each turn now upserts the call here.

Revision ID: jg_0004
Revises: jg_0003
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op

revision: str = "jg_0004"
down_revision: Union[str, None] = "jg_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE TABLE journeyguard.voice_calls (
            session_key       text PRIMARY KEY,
            journey_id        uuid NULL REFERENCES journeyguard.patient_journeys(journey_id),
            patient_id        text NULL,
            started_at        timestamptz NOT NULL DEFAULT now(),
            last_activity_at  timestamptz NOT NULL DEFAULT now(),
            turn_count        integer NOT NULL DEFAULT 0,
            escalated         boolean NOT NULL DEFAULT false,
            handoff           boolean NOT NULL DEFAULT false,
            call              jsonb NOT NULL,
            state             jsonb NOT NULL DEFAULT '{}'::jsonb
        )
        """
    )
    op.execute("CREATE INDEX ix_voice_calls_last_activity ON journeyguard.voice_calls (last_activity_at DESC)")
    op.execute("CREATE INDEX ix_voice_calls_journey ON journeyguard.voice_calls (journey_id)")
    op.execute("GRANT SELECT, INSERT, UPDATE ON journeyguard.voice_calls TO jg_app")
    op.execute("GRANT SELECT ON journeyguard.voice_calls TO jg_sim")


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS journeyguard.voice_calls")
