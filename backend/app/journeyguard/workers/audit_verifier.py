from uuid import UUID

from sqlalchemy import select

from app.journeyguard.models import PatientJourney
from app.journeyguard.security.hashing import verify_chain


async def verify_audit_chains(ctx: dict) -> dict[str, list[dict]]:
    """Walk every journey's event hash chain and report any tamper mismatches (Section 7.4)."""
    uow_factory = ctx["uow_factory"]
    mismatches: list[dict] = []
    checked = 0
    async with uow_factory() as uow:
        jids: list[UUID] = list(
            (await uow.session.execute(select(PatientJourney.journey_id))).scalars().all()
        )
        for jid in jids:
            events = await uow.events.list_for_journey(jid, limit=5000)
            checked += 1
            bad_idx = verify_chain(events)
            if bad_idx is not None:
                mismatches.append({"journey_id": str(jid), "mismatch_index": bad_idx})
    return {"checked_journeys": [{"count": checked}], "mismatches": mismatches}
