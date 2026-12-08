"use client";

import { AlertTriangle, CheckCircle2 } from "lucide-react";
import type { SimulationAssertion } from "@/lib/types";

export function ResultBanner({
  assertions,
  outcome,
  errorMessage,
}: {
  assertions: SimulationAssertion[];
  outcome: string | null;
  errorMessage: string | null;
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
