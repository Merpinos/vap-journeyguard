"use client";

import { CheckCircle2, CircleDashed } from "lucide-react";
import type { SimulationAssertion } from "@/lib/types";

export function AssertionList({
  assertions,
  hasActivity = true,
}: {
  assertions: SimulationAssertion[];
  hasActivity?: boolean;
}) {
  return (
    <section
      aria-label="Automatic Database Assertions"
      className="rounded-xl border border-[#D0D5DD] bg-white p-4 shadow-xs"
    >
      <h2 className="text-base font-semibold text-[#0A2540]">Automatic Assertions</h2>
      {assertions.length === 0 ? (
        <p className="mt-2 text-sm text-[#475467]">
          Assertions are evaluated directly from PostgreSQL once a run starts.
        </p>
      ) : (
        <ul className="mt-3 space-y-2">
          {assertions.map((a) => (
            <li
              key={a.id}
              className={`flex items-start gap-2.5 rounded-lg border p-2.5 text-sm ${
                a.passed
                  ? "border-[#A6F4C5] bg-[#ECFDF3] text-[#101828]"
                  : !hasActivity
                  ? "border-[#D0D5DD] bg-[#F8FAFC] text-[#101828]"
                  : "border-[#FDE68A] bg-[#FEF3C7] text-[#101828]"
              }`}
            >
              {a.passed ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-[#1B7F4B]" aria-hidden="true" />
              ) : (
                <CircleDashed
                  className={`mt-0.5 h-4 w-4 shrink-0 ${!hasActivity ? "text-[#475467]" : "text-[#B45309]"}`}
                  aria-hidden="true"
                />
              )}
              <div className="min-w-0 flex-1">
                <p className="font-semibold">
                  {a.id} · {a.passed ? "PASS" : !hasActivity ? "WAITING FOR STEP" : "PENDING"}
                </p>
                <p className="text-xs text-[#475467]">{a.label}</p>
                <p className="mt-0.5 font-mono-code text-[11px] text-[#475467]">{a.detail}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
