"use client";

import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { BellRing, Bot, Building2, Languages, ShieldCheck, Smartphone, UserRound } from "lucide-react";

import { Badge, buttonClass, Card, PageHeader, useToast } from "@/components/console/ui";
import { API_BASE, jgApi } from "@/lib/api";

function Row({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) {
  return (
    <div className="flex flex-col gap-1 py-3 sm:flex-row sm:items-center sm:justify-between">
      <div>
        <p className="text-sm font-semibold text-ink">{label}</p>
        {hint && <p className="text-xs text-muted">{hint}</p>}
      </div>
      <div className="text-sm text-ink-2">{value}</div>
    </div>
  );
}

export default function SettingsPage() {
  const toast = useToast();
  const status = useQuery({ queryKey: ["voice-status"], queryFn: jgApi.getVoiceStatus, staleTime: 60000 });
  const [testing, setTesting] = useState(false);
  const v = status.data;
  const callPage = `${new URL(API_BASE).origin}/call`;

  const testDesk = async () => {
    setTesting(true);
    try {
      await jgApi.testDeskPhone();
      toast({ tone: "success", title: "Test alert sent to the desk phone", body: "It should arrive in the ntfy app within a few seconds." });
    } catch (e) {
      toast({ tone: "error", title: "Desk phone alert failed", body: e instanceof Error ? e.message : undefined });
    } finally {
      setTesting(false);
    }
  };

  return (
    <div>
      <PageHeader eyebrow="Configuration" title="Settings" description="How the AI receptionist and the front desk are set up. Values are read from the running server." />
      <div className="grid gap-5 xl:grid-cols-2">
        <Card title="Profile" action={<UserRound className="h-4 w-4 text-subtle" aria-hidden="true" />} bodyClassName="divide-y divide-line-soft px-5">
          <Row label="Signed in as" value="Anjali Rao · Receptionist" hint="Demo sign-in: every console user shares the staff role" />
          <Row label="Shift" value="OPD morning and afternoon" />
        </Card>
        <Card title="Hospital" action={<Building2 className="h-4 w-4 text-subtle" aria-hidden="true" />} bodyClassName="divide-y divide-line-soft px-5">
          <Row label="Name" value="Team VAP Hospital" />
          <Row label="Departments" value="10 OPD departments" hint="From the hospital's scheduling system" />
          <Row label="Time zone" value="India Standard Time (UTC+05:30)" />
        </Card>
        <Card title="AI receptionist" action={<Bot className="h-4 w-4 text-subtle" aria-hidden="true" />} bodyClassName="divide-y divide-line-soft px-5">
          <Row label="Status" value={v?.llm_configured ? <Badge tone="success" dot>Online</Badge> : <Badge tone="warning" dot>Offline</Badge>} />
          <Row label="Language model" value={v?.llm_model ?? "—"} />
          <Row label="Speech" value={v ? `${v.stt_provider} speech-to-text · ${v.tts_provider} voice` : "—"} hint={v?.speech_configured ? "Configured" : "Not configured"} />
          <Row label="Web call page" value={<a href={callPage} className="font-semibold text-cobalt hover:underline">{callPage}</a>} hint="Callers talk to Vaani from a phone's browser, free" />
        </Card>
        <Card title="Languages" action={<Languages className="h-4 w-4 text-subtle" aria-hidden="true" />} bodyClassName="divide-y divide-line-soft px-5">
          <Row label="Understands" value="English · Hindi · Hinglish" />
          <Row label="Replies in" value="The caller's own language" />
        </Card>
        <Card title="Safety rules" action={<ShieldCheck className="h-4 w-4 text-subtle" aria-hidden="true" />} bodyClassName="divide-y divide-line-soft px-5">
          <Row label="Diagnosis" value={<Badge tone="danger">Never</Badge>} hint="Vaani gives no medical advice and reads out no results" />
          <Row label="Urgent symptoms" value="Escalate to nurse at once" hint="Fixed safety rules, checked before the AI replies; the caller is told to dial 108" />
          <Row label="Records" value="Only after identity check" hint="Name and registered mobile must match" />
          <Row label="Bookings" value="Confirmed only when verified" hint="Pending until the hospital's system confirms" />
        </Card>
        <Card title="Desk alerts" action={<BellRing className="h-4 w-4 text-subtle" aria-hidden="true" />} bodyClassName="px-5 py-4">
          <p className="flex gap-2 text-sm text-ink-2">
            <Smartphone className="mt-0.5 h-4 w-4 shrink-0 text-subtle" aria-hidden="true" />
            Callers waiting for a person and safety escalations ring the desk phone through the free ntfy app.
          </p>
          <button type="button" className={`${buttonClass.secondary} mt-4`} disabled={testing} onClick={() => void testDesk()}>
            <BellRing className="h-4 w-4" aria-hidden="true" /> {testing ? "Sending…" : "Send a test alert"}
          </button>
        </Card>
      </div>
    </div>
  );
}
