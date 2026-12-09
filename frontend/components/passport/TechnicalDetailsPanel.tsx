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
      className="rounded-xl border border-brand-800/30 bg-card p-5 shadow-sm"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line-soft pb-3">
        <h2 className="text-base font-bold text-brand-900">{dict.technical_panel.title}</h2>
        <span className="rounded-md bg-brand-100 px-2 py-0.5 font-mono text-xs font-semibold text-brand-800">
          Staff View
        </span>
      </div>

      <dl className="mt-4 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="rounded-lg bg-canvas p-3">
          <dt className="text-xs font-semibold text-muted">{dict.technical_panel.current_state}</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-brand-900">{details.state}</dd>
        </div>
        <div className="rounded-lg bg-canvas p-3">
          <dt className="text-xs font-semibold text-muted">{dict.technical_panel.last_verified}</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-brand-900">
            {details.last_verified_state}
          </dd>
        </div>
        <div className="rounded-lg bg-canvas p-3">
          <dt className="text-xs font-semibold text-muted">{dict.technical_panel.needs_human}</dt>
          <dd className="mt-1 font-mono text-sm font-semibold text-brand-900">
            {details.needs_human ? "YES" : "NO"}
          </dd>
        </div>
      </dl>

      <div className="mt-4">
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted">
          {dict.technical_panel.recent_events}
        </h3>
        <div className="mt-2 max-h-56 overflow-y-auto rounded-lg border border-line">
          <table className="w-full text-left text-xs">
            <thead className="bg-canvas text-muted">
              <tr>
                <th className="px-3 py-2 font-semibold">#</th>
                <th className="px-3 py-2 font-semibold">Event</th>
                <th className="px-3 py-2 font-semibold">Transition</th>
                <th className="px-3 py-2 font-semibold">Time</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line-soft">
              {details.events.map((ev) => (
                <tr key={ev.seq} className="hover:bg-canvas">
                  <td className="px-3 py-2 font-mono text-muted">{ev.seq}</td>
                  <td className="px-3 py-2 font-mono font-medium text-brand-900">{ev.event_type}</td>
                  <td className="px-3 py-2 font-mono text-muted">
                    {ev.from && ev.to ? `${ev.from} -> ${ev.to}` : ev.to || "-"}
                  </td>
                  <td className="px-3 py-2 font-mono text-muted">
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
