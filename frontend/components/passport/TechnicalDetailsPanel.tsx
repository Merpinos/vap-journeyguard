"use client";

import type { I18nDict, SupportedLang } from "../../lib/i18n";
import { getDict } from "../../lib/i18n";
import type { PassportTechnicalDetails } from "../../lib/types";

interface TechnicalDetailsPanelProps {
  details: PassportTechnicalDetails;
  lang: SupportedLang;
}

export function TechnicalDetailsPanel({ details, lang }: TechnicalDetailsPanelProps) {
  const dict: I18nDict = getDict(lang);

  return (
    <section
      aria-label={dict.technical_panel.title}
      className="rounded-xl border border-[#123A6B]/30 bg-white p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#E4E7EC] pb-3">
        <h2 className="text-base font-bold text-[#0A2540]">{dict.technical_panel.title}</h2>
        <span className="rounded-md bg-[#E3EFFA] px-2 py-0.5 font-mono text-xs font-semibold text-[#123A6B]">
          Staff View
        </span>
      </div>

      <dl className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-lg bg-[#F3F8FD] p-3">
          <dt className="text-xs font-semibold text-[#475467]">{dict.technical_panel.current_state}</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-[#0A2540]">{details.state}</dd>
        </div>
        <div className="rounded-lg bg-[#F3F8FD] p-3">
          <dt className="text-xs font-semibold text-[#475467]">{dict.technical_panel.last_verified}</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-[#0A2540]">
            {details.last_verified_state}
          </dd>
        </div>
        <div className="rounded-lg bg-[#F3F8FD] p-3">
          <dt className="text-xs font-semibold text-[#475467]">{dict.technical_panel.needs_human}</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-[#0A2540]">
            {details.needs_human ? "YES" : "NO"}
          </dd>
        </div>
      </dl>

      <div className="mt-4">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-[#475467]">
          {dict.technical_panel.recent_events}
        </h3>
        <div className="mt-2 max-h-56 overflow-y-auto rounded-lg border border-[#D0D5DD]">
          <table className="w-full text-left text-xs">
            <thead className="bg-[#F3F8FD] text-[#475467]">
              <tr>
                <th className="px-3 py-2 font-semibold">#</th>
                <th className="px-3 py-2 font-semibold">Event</th>
                <th className="px-3 py-2 font-semibold">Transition</th>
                <th className="px-3 py-2 font-semibold">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E4E7EC]">
              {details.events.map((ev) => (
                <tr key={ev.seq} className="hover:bg-[#F3F8FD]">
                  <td className="px-3 py-2 font-mono text-[#475467]">{ev.seq}</td>
                  <td className="px-3 py-2 font-mono font-medium text-[#0A2540]">{ev.event_type}</td>
                  <td className="px-3 py-2 font-mono text-[#475467]">
                    {ev.from && ev.to ? `${ev.from} -> ${ev.to}` : ev.to || "-"}
                  </td>
                  <td className="px-3 py-2 font-mono text-[#475467]">
                    {new Date(ev.ts).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" })}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </section>
  );
}
