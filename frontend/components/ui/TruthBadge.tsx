"use client";

import { CheckCircle2, FileText, MessageSquare } from "lucide-react";

export type TruthLevel = "CLAIMED" | "RECORDED" | "VERIFIED";

export function TruthBadge({ level, source }: { level: TruthLevel; source?: string | null }) {
  if (level === "VERIFIED") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md bg-[#ECFDF3] px-2 py-0.5 text-xs font-semibold text-[#1B7F4B]">
        <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
        <span>VERIFIED{source ? ` (${source})` : ""}</span>
      </span>
    );
  }
  if (level === "RECORDED") {
    return (
      <span className="inline-flex items-center gap-1 rounded-md bg-[#EDF5FD] px-2 py-0.5 text-xs font-semibold text-[#1D6FB8]">
        <FileText className="h-3.5 w-3.5" aria-hidden="true" />
        <span>RECORDED</span>
      </span>
    );
  }
  return (
    <span className="inline-flex items-center gap-1 rounded-md bg-[#F2F4F7] px-2 py-0.5 text-xs font-semibold text-[#475467]">
      <MessageSquare className="h-3.5 w-3.5" aria-hidden="true" />
      <span>CLAIMED</span>
    </span>
  );
}
