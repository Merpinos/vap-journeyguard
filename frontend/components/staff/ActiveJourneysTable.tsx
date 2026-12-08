"use client";

import type { JourneySummary } from "../../lib/types";
import { StatusChip } from "../ui/StatusChip";

interface ActiveJourneysTableProps {
  journeys: JourneySummary[];
  selectedJourneyId: string | null;
  onSelect: (journey: JourneySummary) => void;
}

export function ActiveJourneysTable({
  journeys,
  selectedJourneyId,
  onSelect,
}: ActiveJourneysTableProps) {
  return (
    <section className="overflow-hidden rounded-xl border border-[#D0D5DD] bg-white shadow-sm">
      <header className="flex items-center justify-between border-b border-[#E4E7EC] px-5 py-4">
        <h2 className="text-lg font-bold text-[#0A2540]">Active Journeys</h2>
        <span className="text-xs font-semibold text-[#475467]">{journeys.length} shown</span>
      </header>

      <div className="overflow-x-auto">
        <table className="w-full border-collapse text-left">
          <thead className="border-b border-[#D0D5DD] bg-[#F3F8FD] text-xs font-semibold uppercase text-[#475467]">
            <tr>
              <th scope="col" className="px-4 py-3">
                Journey
              </th>
              <th scope="col" className="px-4 py-3">
                State
              </th>
              <th scope="col" className="px-4 py-3">
                Verified State
              </th>
              <th scope="col" className="px-4 py-3">
                Flag
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-[#E4E7EC] text-sm">
            {journeys.map((j) => {
              const selected = j.journey_id === selectedJourneyId;
              return (
                <tr
                  key={j.journey_id}
                  onClick={() => onSelect(j)}
                  className={`cursor-pointer transition hover:bg-[#F3F8FD] ${
                    selected ? "bg-[#EDF5FD]" : ""
                  }`}
                >
                  <td className="px-4 py-3.5">
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onSelect(j);
                      }}
                      className="text-left font-semibold text-[#0A2540] hover:text-[#1D6FB8] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
                    >
                      <span>{j.journey_code}</span>{" "}
                      <span className="font-mono text-xs text-[#475467]">{j.patient_id}</span>
                    </button>
                  </td>
                  <td className="px-4 py-3.5">
                    <StatusChip state={j.state} />
                  </td>
                  <td className="px-4 py-3.5 font-mono text-xs text-[#475467]">
                    {j.last_verified_state}
                  </td>
                  <td className="px-4 py-3.5">
                    {j.needs_human ? (
                      <span className="rounded-full bg-[#FEF2F2] px-2.5 py-0.5 text-xs font-semibold text-[#B42318]">
                        Needs human
                      </span>
                    ) : j.is_synthetic ? (
                      <span className="rounded-full bg-[#F2F4F7] px-2.5 py-0.5 text-xs font-semibold text-[#475467]">
                        Simulated
                      </span>
                    ) : (
                      <span className="text-[#475467]">—</span>
                    )}
                  </td>
                </tr>
              );
            })}
            {journeys.length === 0 && (
              <tr>
                <td colSpan={4} className="px-4 py-8 text-center text-sm text-[#475467]">
                  No journeys match the current filter.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  );
}
