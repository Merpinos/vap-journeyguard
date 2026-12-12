"""One patient per slot, one slot per doctor per start time.

Two callers can ask for the same doctor at the same time. These guarantees live in the database, so they
hold however many API processes, workers or callers race:

- mock_hospital.slots: a doctor cannot have two slots that start at the same moment (uq_slot_doctor_time).
  Together with the existing one-confirmed-appointment-per-slot index, no two patients can hold the same
  doctor at the same time.
- journeyguard.appointment_requests: only one patient's booking can be in flight for a slot
  (uq_inflight_request_per_slot). The second caller is told at once that the slot is taken, instead of
  both reaching the hospital; and a slot whose outcome is still being retried or verified is never handed
  to someone else in the meantime.

Data that would break these rules is repaired first, and only where the fix is certain:
- Simulation Lab and test slots (SLOT-SIM-*, SLOT-T-*) were all created at one fixed time; they move to
  distinct times in 2099, outside every real OPD day.
- A slot marked BOOKED with no confirmed appointment is reopened: nobody holds it.
- If two patients' requests are in flight for one slot, the earliest keeps it and the rest go to staff
  review (NEEDS_HUMAN). A patient's request is never dropped silently.
A clash between two real slots stops the migration: a real doctor's schedule is never changed automatically.

Revision ID: jg_0005
Revises: jg_0004
Create Date: 2026-12-12
"""
from typing import Sequence, Union

from alembic import op

revision: str = "jg_0005"
down_revision: Union[str, None] = "jg_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INFLIGHT = "('SUBMITTING','PENDING_RETRY','UNKNOWN_OUTCOME')"


def upgrade() -> None:
    # Lab and test slots: distinct far-future times, one minute apart.
    op.execute(
        """
        WITH lab AS (
            SELECT slot_id, row_number() OVER (ORDER BY starts_at, slot_id) AS n
            FROM mock_hospital.slots
            WHERE slot_id LIKE 'SLOT-SIM-%' OR slot_id LIKE 'SLOT-T-%'
        )
        UPDATE mock_hospital.slots s
        SET starts_at = TIMESTAMPTZ '2099-01-01 00:00+00' + lab.n * INTERVAL '1 minute'
        FROM lab
        WHERE s.slot_id = lab.slot_id
        """
    )
    # A BOOKED slot that no confirmed appointment holds can never be booked again: reopen it.
    op.execute(
        """
        UPDATE mock_hospital.slots s SET status = 'OPEN'
        WHERE s.status = 'BOOKED'
          AND NOT EXISTS (
              SELECT 1 FROM mock_hospital.appointments a WHERE a.slot_id = s.slot_id AND a.status = 'CONFIRMED'
          )
        """
    )
    op.execute(
        """
        DO $$
        DECLARE clash text;
        BEGIN
            SELECT string_agg(doctor_id || ' at ' || starts_at::text, ', ') INTO clash
            FROM (SELECT doctor_id, starts_at FROM mock_hospital.slots
                  GROUP BY doctor_id, starts_at HAVING count(*) > 1) d;
            IF clash IS NOT NULL THEN
                RAISE EXCEPTION 'A doctor has two slots at the same time (%). Resolve these in the schedule, then rerun.', clash;
            END IF;
        END $$
        """
    )
    op.execute("CREATE UNIQUE INDEX uq_slot_doctor_time ON mock_hospital.slots (doctor_id, starts_at)")

    op.execute(
        f"""
        WITH ranked AS (
            SELECT request_id,
                   row_number() OVER (PARTITION BY slot_id ORDER BY created_at, request_id) AS rn
            FROM journeyguard.appointment_requests
            WHERE status IN {INFLIGHT}
        )
        UPDATE journeyguard.appointment_requests r
        SET status = 'NEEDS_HUMAN', last_error_code = 'SLOT_CONFLICT', updated_at = now()
        FROM ranked
        WHERE r.request_id = ranked.request_id AND ranked.rn > 1
        """
    )
    op.execute(
        f"""
        CREATE UNIQUE INDEX uq_inflight_request_per_slot ON journeyguard.appointment_requests (slot_id)
        WHERE status IN {INFLIGHT}
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS journeyguard.uq_inflight_request_per_slot")
    op.execute("DROP INDEX IF EXISTS mock_hospital.uq_slot_doctor_time")
