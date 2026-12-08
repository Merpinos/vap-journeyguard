"use client";

import { CheckCheck, Play, RotateCcw, Zap } from "lucide-react";
import type { JourneySummary, SimulationScenario } from "@/lib/types";

interface RunSetupBarProps {
  journeys: JourneySummary[];
  scenarios: SimulationScenario[];
  selectedJourneyId: string;
  selectedScenario: string;
  hasActiveRun: boolean;
  busy: boolean;
  onSelectJourney: (id: string) => void;
  onSelectScenario: (code: string) => void;
  onStart: () => void;
  onAutoRun?: () => void;
  onAutoRunAll?: () => void;
  onRequestReset: () => void;
}

export function RunSetupBar({
  journeys,
  scenarios,
  selectedJourneyId,
  selectedScenario,
  hasActiveRun,
  busy,
  onSelectJourney,
  onSelectScenario,
  onStart,
  onAutoRun,
  onAutoRunAll,
  onRequestReset,
}: RunSetupBarProps) {
  return (
    <section
      aria-label="Simulation Run Setup"
      className="rounded-xl border border-[#D0D5DD] bg-white p-4 shadow-xs"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-[#0A2540]">1. Run Setup</h2>
        <span className="rounded-full bg-[#E3EFFA] px-2.5 py-0.5 text-xs font-semibold text-[#123A6B]">
          Scripted Channel
        </span>
      </div>

      <div className="space-y-3">
        <div>
          <label htmlFor="journey-picker" className="block text-sm font-semibold text-[#101828]">
            Synthetic Journey
          </label>
          <select
            id="journey-picker"
            value={selectedJourneyId}
            onChange={(e) => onSelectJourney(e.target.value)}
            className="mt-1 min-h-[44px] w-full rounded-lg border border-[#D0D5DD] bg-white px-3 text-sm text-[#101828] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            {journeys.map((j) => (
              <option key={j.journey_id} value={j.journey_id}>
                {j.journey_code} · {j.patient_id} ({j.state})
              </option>
            ))}
          </select>
        </div>

        <div>
          <label htmlFor="scenario-picker" className="block text-sm font-semibold text-[#101828]">
            Failure Scenario
          </label>
          <select
            id="scenario-picker"
            value={selectedScenario}
            onChange={(e) => onSelectScenario(e.target.value)}
            className="mt-1 min-h-[44px] w-full rounded-lg border border-[#D0D5DD] bg-white px-3 text-sm text-[#101828] focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
          >
            {scenarios.map((s) => (
              <option key={s.code} value={s.code}>
                {s.title}
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-2 pt-1">
          {onAutoRun && (
            <button
              type="button"
              disabled={busy}
              onClick={onAutoRun}
              className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg bg-[#057A55] px-4 text-sm font-semibold text-white hover:bg-[#046C4E] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              <Zap className="h-4 w-4" aria-hidden="true" />
              <span>Auto-Run Full Scenario</span>
            </button>
          )}

          {onAutoRunAll && (
            <button
              type="button"
              disabled={busy}
              onClick={onAutoRunAll}
              className="inline-flex min-h-[44px] w-full items-center justify-center gap-2 rounded-lg border border-[#057A55] bg-[#ECFDF3] px-4 text-sm font-semibold text-[#046C4E] hover:bg-[#D1FAE5] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              <CheckCheck className="h-4 w-4" aria-hidden="true" />
              <span>Run All 5 Scenarios</span>
            </button>
          )}

          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              disabled={busy || !selectedJourneyId}
              onClick={onStart}
              className="inline-flex min-h-[44px] flex-1 items-center justify-center gap-2 rounded-lg bg-[#123A6B] px-4 text-sm font-semibold text-white hover:bg-[#0A2540] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              <Play className="h-4 w-4" aria-hidden="true" />
              <span>Start Simulation</span>
            </button>

            <button
              type="button"
              disabled={busy || !hasActiveRun}
              onClick={onRequestReset}
              className="inline-flex min-h-[44px] items-center justify-center gap-2 rounded-lg border border-[#D0D5DD] bg-white px-3 text-sm font-semibold text-[#101828] hover:bg-[#F3F8FD] disabled:opacity-50 focus-visible:outline-2 focus-visible:outline-[#1D6FB8]"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              <span>Reset</span>
            </button>
          </div>
        </div>
      </div>
    </section>
  );
}
