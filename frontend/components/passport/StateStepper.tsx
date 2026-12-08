"use client";

import { AlertTriangle, Calendar, Check, Clock, CircleDot } from "lucide-react";
import type { I18nDict, SupportedLang } from "../../lib/i18n";
import { getDict } from "../../lib/i18n";
import type { PassportStep } from "../../lib/types";

interface StateStepperProps {
  steps: PassportStep[];
  lang: SupportedLang;
}

export function StateStepper({ steps, lang }: StateStepperProps) {
  const dict: I18nDict = getDict(lang);

  return (
    <section
      aria-label={dict.journey_progress_aria}
      className="rounded-xl border border-[#D0D5DD] bg-white p-5 shadow-sm sm:p-6"
    >
      <ol className="grid grid-cols-1 gap-4 sm:grid-cols-5">
        {steps.map((step) => {
          const isDone = step.status === "done";
          const isActive = step.status === "active";
          const isAttention = step.status === "attention";

          const circleClass = isDone
            ? "bg-[#ECFDF3] text-[#1B7F4B] border border-[#1B7F4B]/30"
            : isAttention
              ? "bg-[#FEF3C7] text-[#B45309] border-2 border-[#B45309]"
              : isActive
                ? "bg-[#EDF5FD] text-[#1D6FB8] border-2 border-[#1D6FB8]"
                : "bg-[#F2F4F7] text-[#475467] border border-[#D0D5DD]";

          const statusTextClass = isDone
            ? "text-[#1B7F4B]"
            : isAttention
              ? "text-[#B45309]"
              : isActive
                ? "text-[#1D6FB8]"
                : "text-[#475467]";

          const Icon = isDone
            ? Check
            : isAttention
              ? AlertTriangle
              : isActive
                ? Clock
                : step.id === "followup"
                  ? Calendar
                  : CircleDot;

          return (
            <li key={step.id} className="flex items-center gap-3 sm:flex-col sm:items-start sm:gap-2">
              <span
                className={`inline-flex h-9 w-9 shrink-0 items-center justify-center rounded-full ${circleClass}`}
              >
                <Icon className="h-4 w-4" aria-hidden="true" />
              </span>
              <div>
                <p className="text-sm font-semibold text-[#0A2540]">
                  {dict.step_labels[step.id] || step.label}
                </p>
                <p className={`text-xs font-semibold ${statusTextClass}`}>
                  {dict.step_status[step.status]}
                </p>
              </div>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
