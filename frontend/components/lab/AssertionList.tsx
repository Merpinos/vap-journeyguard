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
      className="rounded-lg border border-line bg-card p-4 shadow-xs"
    >
      <h2 className="text-base font-semibold text-brand-900">Automatic Assertions</h2>
      {assertions.length === 0 ? (
        <p className="mt-2 text-sm text-muted">
          Assertions are evaluated directly from PostgreSQL once a run starts.
        </p>
      ) : (
        <ul className="mt-3 space-y-2">
          {assertions.map((a) => (
            <li
              key={a.id}
              className={`flex items-start gap-2.5 rounded-lg border p-2.5 text-sm ${
                a.passed
                  ? "border-success-border bg-success-surface text-ink"
                  : !hasActivity
                  ? "border-line bg-surface-3 text-ink"
                  : "border-warning-border bg-warning-surface text-ink"
              }`}
            >
              {a.passed ? (
                <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden="true" />
              ) : (
                <CircleDashed
                  className={`mt-0.5 h-4 w-4 shrink-0 ${!hasActivity ? "text-muted" : "text-warning"}`}
                  aria-hidden="true"
                />
              )}
              <div className="min-w-0 flex-1">
                <p className="font-semibold">
                  {a.id} · {a.passed ? "PASS" : !hasActivity ? "WAITING FOR STEP" : "PENDING"}
                </p>
                <p className="text-xs text-muted">{a.label}</p>
                <p className="mt-0.5 font-mono-code text-[11px] text-muted">{a.detail}</p>
              </div>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
