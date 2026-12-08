"use client";

import { AlertTriangle, CheckCircle2, Info } from "lucide-react";
import type { SimulationAssertion } from "@/lib/types";

export function ResultBanner({
  assertions,
  outcome,
  errorMessage,
  hasActivity = true,
}: {
  assertions: SimulationAssertion[];
  outcome: string | null;
  errorMessage: string | null;
  hasActivity?: boolean;
}) {
  if (errorMessage) {
    return (
      <div
        role="alert"
        className="flex items-center gap-3 rounded-xl border border-[#FECACA] bg-[#FEF2F2] p-4 text-sm font-semibold text-[#B42318]"
      >
        <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
        <span>Backend error: {errorMessage}</span>
      </div>
    );
  }

  if (assertions.length === 0) return null;

  const allPassed = assertions.every((a) => a.passed);

  if (!allPassed && !hasActivity) {
    return (
      <div
        role="status"
        className="flex items-center gap-3 rounded-xl border border-[#B2DDFF] bg-[#EFF8FF] p-4 text-sm font-semibold text-[#123A6B]"
      >
        <Info className="h-5 w-5 shrink-0 text-[#1D6FB8]" aria-hidden="true" />
        <span>
          Step-by-step run ready — inject a fault or trigger an action on the left, or click Auto-Run Full Scenario.
        </span>
      </div>
    );
  }

  return (
    <div
      role="status"
      className={`flex items-center gap-3 rounded-xl border p-4 text-sm font-semibold ${
        allPassed
          ? "border-[#A6F4C5] bg-[#ECFDF3] text-[#1B7F4B]"
          : "border-[#FDE68A] bg-[#FEF3C7] text-[#B45309]"
      }`}
    >
      {allPassed ? (
        <CheckCircle2 className="h-5 w-5 shrink-0" aria-hidden="true" />
      ) : (
        <AlertTriangle className="h-5 w-5 shrink-0" aria-hidden="true" />
      )}
      <span>{outcome || (allPassed ? "All assertions passed." : "Pending assertions.")}</span>
    </div>
  );
}
