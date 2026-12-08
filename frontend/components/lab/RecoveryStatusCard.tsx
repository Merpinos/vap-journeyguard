"use client";

import { StatusChip } from "@/components/ui/StatusChip";
import { TruthBadge } from "@/components/ui/TruthBadge";
import type { DbSnapshot, SimulationRun } from "@/lib/types";

export function RecoveryStatusCard({
  run,
  snapshot,
}: {
  run: SimulationRun | undefined;
  snapshot: DbSnapshot | undefined;
}) {
  const j = snapshot?.journey;
  const req = snapshot?.requests[0];
  const truthLevel = req?.verified ? "VERIFIED" : req ? "RECORDED" : "CLAIMED";

  return (
    <section
      aria-label="Recovery Status"
      className="rounded-xl border border-[#D0D5DD] bg-white p-4 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-base font-semibold text-[#0A2540]">Engine & Truth Status</h2>
        {j && <StatusChip state={j.state} />}
      </div>

      <dl className="mt-3 grid grid-cols-2 gap-3 text-sm">
        <div className="rounded-lg bg-[#F3F8FD] p-2.5">
          <dt className="text-xs font-medium text-[#475467]">Truth Ladder</dt>
          <dd className="mt-1">
            <TruthBadge level={truthLevel} source={req?.verification_source} />
          </dd>
        </div>
        <div className="rounded-lg bg-[#F3F8FD] p-2.5">
          <dt className="text-xs font-medium text-[#475467]">Last Verified State</dt>
          <dd className="mt-1 font-mono-code text-xs font-semibold text-[#0A2540]">
            {j?.last_verified_state || "—"}
          </dd>
        </div>
        <div className="rounded-lg bg-[#F3F8FD] p-2.5">
          <dt className="text-xs font-medium text-[#475467]">Attempts / Version</dt>
          <dd className="mt-1 font-mono-code tabular-nums text-xs font-semibold text-[#0A2540]">
            {req?.attempt_count ?? 0} attempt(s) · v{j?.version ?? 0}
          </dd>
        </div>
        <div className="rounded-lg bg-[#F3F8FD] p-2.5">
          <dt className="text-xs font-medium text-[#475467]">Run Status</dt>
          <dd className="mt-1 font-mono-code text-xs font-semibold text-[#0A2540]">
            {run?.status || "IDLE"}
          </dd>
        </div>
      </dl>
    </section>
  );
}
