"use client";

import { useState } from "react";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BellRing, CheckCheck, HeartPulse, PhoneCall, ShieldCheck, Siren } from "lucide-react";

import { Badge, buttonClass, Card, EmptyState, ErrorNote, Modal, PageHeader, Segmented, Skeleton, Tone, useToast } from "@/components/console/ui";
import { jgApi } from "@/lib/api";
import { ago, CentreEscalation, consoleApi, istDateTime } from "@/lib/console";

const PRIORITY: Record<string, { label: string; tone: Tone; rank: number }> = {
  EMERGENT: { label: "P1 · Emergency", tone: "danger", rank: 0 },
  URGENT: { label: "P2 · Urgent", tone: "action", rank: 1 },
  UNCERTAIN: { label: "P3 · Check", tone: "warning", rank: 2 },
};
const STATUS_LABEL: Record<string, { label: string; tone: Tone }> = {
  TRIGGERED: { label: "Waiting for a nurse", tone: "danger" },
  NOTIFIED: { label: "Nurse alerted", tone: "action" },
  ACKNOWLEDGED: { label: "Nurse on it", tone: "info" },
  HANDOFF_COMPLETED: { label: "Nurse spoke to caller", tone: "info" },
  FALLBACK_TRIGGERED: { label: "Backup alert sent", tone: "warning" },
  RESOLVED: { label: "Resolved", tone: "success" },
};
const SOURCE: Record<string, string> = {
  CIRCUIT_BREAKER: "Safety rule during a call",
  KEYWORD_FALLBACK: "Safety keyword",
  STAFF: "Front desk",
  SIMULATOR: "Simulation run",
};

export default function EscalationsPage() {
  const [scope, setScope] = useState<"open" | "all">("open");
  const list = useQuery({ queryKey: ["escalations", scope], queryFn: () => consoleApi.escalations(scope), refetchInterval: 15000 });
  const [resolving, setResolving] = useState<CentreEscalation | null>(null);
  const items = [...(list.data?.items ?? [])].sort(
    (a, b) => (PRIORITY[a.urgency]?.rank ?? 3) - (PRIORITY[b.urgency]?.rank ?? 3) || (a.triggered_at < b.triggered_at ? 1 : -1)
  );
  const counts = list.data?.counts ?? {};
  const open = Object.entries(counts).reduce((n, [k, v]) => (k === "RESOLVED" ? n : n + v), 0);

  return (
    <div>
      <PageHeader
        eyebrow="Safety"
        title="Emergency Escalation Centre"
        description="When a caller mentions something a safety rule treats as urgent, Vaani stops, tells them to call 108 if it is an emergency, and alerts the nurse on duty here."
        actions={
          <Segmented
            label="Show"
            value={scope}
            onChange={setScope}
            options={[
              { value: "open", label: `Open (${open})` },
              { value: "all", label: "All" },
            ]}
          />
        }
      />
      <div className="mb-5 flex gap-3 rounded-2xl border border-danger-border bg-danger-surface p-4 text-sm text-danger">
        <HeartPulse className="mt-0.5 h-5 w-5 shrink-0" aria-hidden="true" />
        <p>
          <span className="font-semibold">Vaani never diagnoses.</span> An escalation means a fixed safety rule matched what the caller said. It is not a
          medical assessment: a nurse or doctor speaks to the caller and decides what happens next.
        </p>
      </div>
      <ErrorNote error={list.error} />
      <Card bodyClassName="p-0">
        {list.isLoading ? (
          <Skeleton className="m-4 h-[300px]" />
        ) : items.length === 0 ? (
          <EmptyState icon={ShieldCheck} title={scope === "open" ? "No open escalations" : "No escalations yet"}>
            {scope === "open" ? "Every escalation has been picked up and closed by a clinician." : "Escalations raised on calls will be listed here."}
          </EmptyState>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[900px] text-sm">
              <thead>
                <tr className="bg-surface-3 text-left text-[11px] font-semibold uppercase tracking-wider text-subtle">
                  <th className="px-4 py-2.5">Priority</th>
                  <th className="px-4 py-2.5">Patient</th>
                  <th className="px-4 py-2.5">Reason and summary</th>
                  <th className="px-4 py-2.5">Raised</th>
                  <th className="px-4 py-2.5">Assigned nurse</th>
                  <th className="px-4 py-2.5">Status</th>
                  <th className="px-4 py-2.5 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line-soft">
                {items.slice(0, 60).map((e) => (
                  <EscalationRow key={e.escalation_id} e={e} onResolve={() => setResolving(e)} />
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
      <ResolveDialog escalation={resolving} onClose={() => setResolving(null)} />
    </div>
  );
}

function EscalationRow({ e, onResolve }: { e: CentreEscalation; onResolve: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [busy, setBusy] = useState(false);
  const pr = PRIORITY[e.urgency] ?? { label: e.urgency, tone: "neutral" as Tone };
  const st = STATUS_LABEL[e.status] ?? { label: e.status, tone: "neutral" as Tone };
  const act = async (fn: () => Promise<unknown>, done: string) => {
    setBusy(true);
    try {
      await fn();
      toast({ tone: "success", title: done });
      void qc.invalidateQueries({ queryKey: ["escalations"] });
    } catch (err) {
      toast({ tone: "error", title: "That did not go through", body: err instanceof Error ? err.message : undefined });
    } finally {
      setBusy(false);
    }
  };
  const resolved = e.status === "RESOLVED";
  return (
    <tr className={resolved ? "text-muted" : ""}>
      <td className="px-4 py-3">
        <Badge tone={resolved ? "neutral" : pr.tone}>
          {!resolved && e.urgency === "EMERGENT" && <Siren className="h-3 w-3" aria-hidden="true" />}
          {pr.label}
        </Badge>
      </td>
      <td className="px-4 py-3">
        <p className="font-semibold text-ink">{e.patient_name ?? "Unidentified caller"}</p>
        <p className="text-xs text-subtle">{e.patient_id ?? e.journey_code}</p>
      </td>
      <td className="max-w-[340px] px-4 py-3">
        <p className="text-xs font-semibold text-ink-2">{SOURCE[e.risk_source] ?? e.risk_source}</p>
        <p className="line-clamp-2 text-xs text-muted">{e.concern_summary ?? "—"}</p>
      </td>
      <td className="px-4 py-3 text-xs">
        <p className="text-ink-2">{istDateTime(e.triggered_at)}</p>
        <p className="text-subtle">{ago(e.triggered_at)}</p>
      </td>
      <td className="px-4 py-3 text-xs text-ink-2">{e.acknowledged_by ? e.acknowledged_by.replace(/^ui-/, "") : <span className="text-subtle">Unassigned</span>}</td>
      <td className="px-4 py-3">
        <Badge tone={st.tone}>{st.label}</Badge>
      </td>
      <td className="px-4 py-3 text-right">
        {!resolved && (
          <div className="flex justify-end gap-1.5">
            {(e.status === "TRIGGERED" || e.status === "NOTIFIED" || e.status === "FALLBACK_TRIGGERED") && (
              <button type="button" className={buttonClass.secondary} disabled={busy} onClick={() => void act(() => jgApi.acknowledgeEscalation(e.escalation_id), "Assigned to you")}>
                <BellRing className="h-4 w-4" aria-hidden="true" /> Take it
              </button>
            )}
            {e.status === "ACKNOWLEDGED" && (
              <button type="button" className={buttonClass.cobalt} disabled={busy} onClick={() => void act(() => jgApi.handoffComplete(e.escalation_id, "PHONE"), "Logged: nurse spoke to the caller")}>
                <PhoneCall className="h-4 w-4" aria-hidden="true" /> Spoke to caller
              </button>
            )}
            {(e.status === "ACKNOWLEDGED" || e.status === "HANDOFF_COMPLETED") && (
              <button type="button" className={buttonClass.primary} disabled={busy} onClick={onResolve}>
                <CheckCheck className="h-4 w-4" aria-hidden="true" /> Resolve
              </button>
            )}
            {e.session_id && (
              <Link href={`/journeyguard/calls`} className={buttonClass.ghost}>
                Call
              </Link>
            )}
          </div>
        )}
        {resolved && e.resolution_note && <span className="text-xs text-subtle">{e.resolution_note}</span>}
      </td>
    </tr>
  );
}

function ResolveDialog({ escalation, onClose }: { escalation: CentreEscalation | null; onClose: () => void }) {
  const qc = useQueryClient();
  const toast = useToast();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const submit = async () => {
    if (!escalation) return;
    setBusy(true);
    try {
      await jgApi.resolveEscalation(escalation.escalation_id, "RESUME", note.trim() || "Clinician spoke to the caller and closed the escalation.");
      toast({ tone: "success", title: "Escalation resolved" });
      void qc.invalidateQueries({ queryKey: ["escalations"] });
      setNote("");
      onClose();
    } catch (e) {
      toast({ tone: "error", title: "Could not resolve", body: e instanceof Error ? e.message : undefined });
    } finally {
      setBusy(false);
    }
  };
  return (
    <Modal open={!!escalation} title="Resolve escalation" onClose={onClose}>
      <label className="block text-sm font-semibold text-ink" htmlFor="resolution">
        What did the clinician decide?
      </label>
      <textarea
        id="resolution"
        value={note}
        onChange={(e) => setNote(e.target.value)}
        rows={4}
        placeholder="For example: nurse called back, advised to come to the emergency department."
        className="mt-2 w-full rounded-xl border border-line bg-card p-3 text-sm focus:border-cobalt focus:outline-none focus:ring-2 focus:ring-cobalt/20"
      />
      <div className="mt-4 flex justify-end gap-2">
        <button type="button" className={buttonClass.secondary} onClick={onClose}>
          Back
        </button>
        <button type="button" className={buttonClass.primary} disabled={busy} onClick={() => void submit()}>
          {busy ? "Saving…" : "Resolve"}
        </button>
      </div>
    </Modal>
  );
}
