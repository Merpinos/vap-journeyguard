"use client";

import { useEffect, useRef, useState } from "react";
import type { DbSnapshot } from "@/lib/types";

type TabKey = "Journey" | "Requests" | "Hospital" | "Tasks" | "Escalation";

export function DbVerificationPanel({ snapshot }: { snapshot: DbSnapshot | undefined }) {
  const [tab, setTab] = useState<TabKey>("Journey");
  const prevRef = useRef<DbSnapshot | undefined>(undefined);
  const [changedTabs, setChangedTabs] = useState<Set<TabKey>>(new Set());

  useEffect(() => {
    if (!snapshot) return;
    const prev = prevRef.current;
    if (prev) {
      const nextChanged = new Set<TabKey>();
      if (JSON.stringify(prev.journey) !== JSON.stringify(snapshot.journey)) nextChanged.add("Journey");
      if (JSON.stringify(prev.requests) !== JSON.stringify(snapshot.requests)) nextChanged.add("Requests");
      if (JSON.stringify(prev.hospital) !== JSON.stringify(snapshot.hospital)) nextChanged.add("Hospital");
      if (JSON.stringify(prev.tasks) !== JSON.stringify(snapshot.tasks)) nextChanged.add("Tasks");
      if (JSON.stringify(prev.escalations) !== JSON.stringify(snapshot.escalations)) nextChanged.add("Escalation");
      setChangedTabs(nextChanged);
    }
    prevRef.current = snapshot;
  }, [snapshot]);

  const tabs: TabKey[] = ["Journey", "Requests", "Hospital", "Tasks", "Escalation"];

  return (
    <section
      aria-label="Read-Only Database Proof"
      className="rounded-xl border border-[#D0D5DD] bg-white p-4 shadow-xs"
    >
      <div className="mb-3 flex items-center justify-between">
        <h2 className="text-base font-semibold text-[#0A2540]">Database Proof (Read-Only)</h2>
        <span className="text-xs font-medium text-[#475467]">PostgreSQL 16</span>
      </div>

      <div role="tablist" className="flex flex-wrap gap-1.5 border-b border-[#D0D5DD] pb-2">
        {tabs.map((t) => {
          const isChanged = changedTabs.has(t);
          const active = tab === t;
          return (
            <button
              key={t}
              role="tab"
              aria-selected={active}
              type="button"
              onClick={() => setTab(t)}
              className={`min-h-[36px] rounded-md px-2.5 text-xs font-semibold transition focus-visible:outline-2 focus-visible:outline-[#1D6FB8] ${
                active
                  ? "bg-[#123A6B] text-white"
                  : isChanged
                  ? "bg-[#E3EFFA] text-[#1D6FB8]"
                  : "bg-[#F3F8FD] text-[#475467] hover:bg-[#E3EFFA]"
              }`}
            >
              {t}
              {isChanged && <span className="ml-1 text-[10px] underline">changed</span>}
            </button>
          );
        })}
      </div>

      <div className="mt-3 max-h-60 overflow-auto rounded-lg bg-[#0A2540] p-3 text-xs text-[#E3EFFA] font-mono-code">
        {!snapshot ? (
          <p>No active snapshot yet.</p>
        ) : (
          <pre className="whitespace-pre-wrap break-words">
            {tab === "Journey" && JSON.stringify(snapshot.journey, null, 2)}
            {tab === "Requests" && JSON.stringify(snapshot.requests, null, 2)}
            {tab === "Hospital" && JSON.stringify(snapshot.hospital, null, 2)}
            {tab === "Tasks" && JSON.stringify(snapshot.tasks, null, 2)}
            {tab === "Escalation" && JSON.stringify(snapshot.escalations, null, 2)}
          </pre>
        )}
      </div>
    </section>
  );
}
