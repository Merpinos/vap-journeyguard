"""Front-desk records: pre-visit intake and cross-call memory checkpoints, staff callback tasks.

Revision ID: jg_0003
Revises: jg_0002
Create Date: 2026-12-09
"""
from typing import Sequence, Union

from alembic import op

revision: str = "jg_0003"
down_revision: Union[str, None] = "jg_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("ALTER TABLE journeyguard.journey_checkpoints DROP CONSTRAINT IF EXISTS journey_checkpoints_kind_check")
    op.execute(
        "ALTER TABLE journeyguard.journey_checkpoints ADD CONSTRAINT journey_checkpoints_kind_check "
        "CHECK (kind IN ('INTENT','VERIFIED','INTAKE','CALL_MEMORY'))"
    )
    op.execute("ALTER TABLE journeyguard.pending_tasks DROP CONSTRAINT IF EXISTS pending_tasks_task_type_check")
    op.execute(
        "ALTER TABLE journeyguard.pending_tasks ADD CONSTRAINT pending_tasks_task_type_check CHECK (task_type IN ("
        "'RETRY_BOOKING','VERIFY_BOOKING','FOLLOW_UP_AFTER_REPORT','PREPARATION_INSTRUCTIONS','NOTIFY_PATIENT',"
        "'STAFF_REVIEW','STAFF_CALLBACK'))"
    )


def downgrade() -> None:
    op.execute("DELETE FROM journeyguard.journey_checkpoints WHERE kind IN ('INTAKE','CALL_MEMORY')")
    op.execute("ALTER TABLE journeyguard.journey_checkpoints DROP CONSTRAINT IF EXISTS journey_checkpoints_kind_check")
    op.execute(
        "ALTER TABLE journeyguard.journey_checkpoints ADD CONSTRAINT journey_checkpoints_kind_check "
        "CHECK (kind IN ('INTENT','VERIFIED'))"
    )
    op.execute("DELETE FROM journeyguard.pending_tasks WHERE task_type = 'STAFF_CALLBACK'")
    op.execute("ALTER TABLE journeyguard.pending_tasks DROP CONSTRAINT IF EXISTS pending_tasks_task_type_check")
    op.execute(
        "ALTER TABLE journeyguard.pending_tasks ADD CONSTRAINT pending_tasks_task_type_check CHECK (task_type IN ("
        "'RETRY_BOOKING','VERIFY_BOOKING','FOLLOW_UP_AFTER_REPORT','PREPARATION_INSTRUCTIONS','NOTIFY_PATIENT',"
        "'STAFF_REVIEW'))"
    )
