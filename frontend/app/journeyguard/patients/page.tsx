"use client";

import { Suspense, useEffect, useState } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { useRouter, useSearchParams } from "next/navigation";
import { CalendarPlus, ChevronLeft, ChevronRight, FileText, PhoneCall, Search, Sparkles, Stethoscope, UserRound, Users, X } from "lucide-react";

import { BookingModal } from "@/components/console/BookingModal";
import { Badge, buttonClass, Card, DoctorAvatar, EmptyState, ErrorNote, Monogram, PageHeader, Skeleton, Tone } from "@/components/console/ui";
import { jgApi } from "@/lib/api";
import { ago, consoleApi, DirectoryPatient, doctorById, istDate, istDateTime, istTime, LANGUAGE_LABEL, stateLabel } from "@/lib/console";

const FILTERS = [
  { value: "all", label: "All patients" },
  { value: "called", label: "Called Vaani" },
  { value: "upcoming", label: "Upcoming visit" },
  { value: "needs_person", label: "Needs a person" },
  { value: "new", label: "New this week" },
];
const PAGE = 20;

function stateTone(state: string | null, needsHuman: boolean): Tone {
  if (needsHuman || state === "ESCALATED" || state === "HUMAN_REVIEW_REQUIRED") return "danger";
  if (state === "APPOINTMENT_CONFIRMED" || state === "FOLLOW_UP_BOOKED" || state === "VISIT_COMPLETED") return "success";
  if (state === "PENDING_VERIFICATION" || state === "SERVICE_UNAVAILABLE" || state === "INTERRUPTED") return "warning";
  return "neutral";
}

export default function PatientsPage() {
  return (
    <Suspense fallback={<Skeleton className="h-[70vh]" />}>
      <Patients />
    </Suspense>
  );
}

function Patients() {
  const params = useSearchParams();
  const router = useRouter();
  const [term, setTerm] = useState(params.get("q") ?? "");
  const [query, setQuery] = useState(params.get("q") ?? "");
  const [status, setStatus] = useState("all");
  const [page, setPage] = useState(0);
  const selectedId = params.get("id");

  useEffect(() => {
    setTerm(params.get("q") ?? "");
    setQuery(params.get("q") ?? "");
  }, [params]);
  useEffect(() => {
    const id = setTimeout(() => setQuery(term.trim()), 300);
    return () => clearTimeout(id);
  }, [term]);
  useEffect(() => setPage(0), [query, status]);

  const list = useQuery({
    queryKey: ["console", "patients", query, status, page],
    queryFn: () => consoleApi.patients({ q: query, status, limit: PAGE, offset: page * PAGE }),
    placeholderData: (prev) => prev,
  });
  const total = list.data?.total ?? 0;
  const open = (id: string | null) => {
    const sp = new URLSearchParams(params.toString());
    if (id) sp.set("id", id);
    else sp.delete("id");
    router.replace(`/journeyguard/patients?${sp.toString()}`, { scroll: false });
  };

  return (
    <div>
      <PageHeader
        eyebrow="Records"
        title="Patients"
        description="Everyone registered with the hospital, with their journey, next visit and calls with Vaani. All records here are fictional demo data."
      />
      <div className="grid gap-5 2xl:grid-cols-[minmax(0,1fr)_460px]">
        <Card bodyClassName="p-0">
          <div className="flex flex-col gap-3 border-b border-line-soft p-4 lg:flex-row lg:items-center">
            <label className="relative flex-1">
              <span className="sr-only">Search patients</span>
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-subtle" aria-hidden="true" />
              <input
                value={term}
                onChange={(e) => setTerm(e.target.value)}
                placeholder="Search by name, patient ID, journey code or last 4 digits"
                className="h-10 w-full rounded-xl border border-line bg-surface-3 pl-9 pr-3 text-sm focus:border-cobalt focus:bg-card focus:outline-none focus:ring-2 focus:ring-cobalt/20"
              />
            </label>
            <div className="flex flex-wrap gap-1.5" role="radiogroup" aria-label="Filter patients">
              {FILTERS.map((f) => (
                <button
                  key={f.value}
                  type="button"
                  role="radio"
                  aria-checked={status === f.value}
                  onClick={() => setStatus(f.value)}
                  className={`min-h-[34px] rounded-full border px-3 text-xs font-semibold transition ${
                    status === f.value ? "border-brand-900 bg-brand-900 text-white" : "border-line text-ink-2 hover:bg-surface-3"
                  }`}
                >
                  {f.label}
                </button>
              ))}
            </div>
          </div>
          <ErrorNote error={list.error} />
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="bg-surface-3 text-left text-[11px] font-semibold uppercase tracking-wider text-subtle">
                  <th className="px-4 py-2.5">Patient</th>
                  <th className="px-4 py-2.5">Mobile</th>
                  <th className="px-4 py-2.5">Journey</th>
                  <th className="px-4 py-2.5">Next visit</th>
                  <th className="px-4 py-2.5 text-right">Calls</th>
                  <th className="px-4 py-2.5 text-right">Last activity</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line-soft">
                {list.isLoading &&
                  Array.from({ length: 6 }, (_, i) => (
                    <tr key={i}>
                      <td colSpan={6} className="px-4 py-3">
                        <Skeleton className="h-8" />
                      </td>
                    </tr>
                  ))}
                {list.data?.items.map((p) => (
                  <PatientRow key={p.patient_id} p={p} active={p.patient_id === selectedId} onOpen={() => open(p.patient_id)} />
                ))}
              </tbody>
            </table>
            {list.data && list.data.items.length === 0 && (
              <EmptyState icon={Users} title="No patients match">
                Try a different name, the patient ID, or the last four digits of their mobile.
              </EmptyState>
            )}
          </div>
          <div className="flex items-center justify-between border-t border-line-soft px-4 py-3 text-xs text-muted">
            <span>
              {total ? `${page * PAGE + 1}–${Math.min(total, (page + 1) * PAGE)} of ${total.toLocaleString("en-IN")}` : "0 patients"}
            </span>
            <span className="flex gap-1">
              <button type="button" className={buttonClass.ghost} disabled={page === 0} onClick={() => setPage((p) => p - 1)} aria-label="Previous page">
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              </button>
              <button
                type="button"
                className={buttonClass.ghost}
                disabled={(page + 1) * PAGE >= total}
                onClick={() => setPage((p) => p + 1)}
                aria-label="Next page"
              >
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </button>
            </span>
          </div>
        </Card>

        {selectedId ? (
          <PatientProfile patientId={selectedId} summary={list.data?.items.find((p) => p.patient_id === selectedId)} onClose={() => open(null)} />
        ) : (
          <Card className="hidden 2xl:block">
            <EmptyState icon={UserRound} title="Select a patient">
              Their profile, appointments, calls with Vaani and record references open here.
            </EmptyState>
          </Card>
        )}
      </div>
    </div>
  );
}

function PatientRow({ p, active, onOpen }: { p: DirectoryPatient; active: boolean; onOpen: () => void }) {
  const doc = doctorById(p.next_appointment?.doctor_id);
  return (
    <tr
      onClick={onOpen}
      className={`cursor-pointer transition ${active ? "bg-brand-100" : "hover:bg-surface-3"}`}
      aria-selected={active}
    >
      <td className="px-4 py-3">
        <button type="button" onClick={onOpen} className="flex items-center gap-3 text-left focus-visible:outline-2 focus-visible:outline-cobalt">
          <Monogram name={p.full_name} size={34} tone="bone" />
          <span>
            <span className="block font-semibold text-ink">{p.full_name}</span>
            <span className="block text-xs text-subtle">
              {p.patient_id} · {LANGUAGE_LABEL[p.language] ?? p.language}
            </span>
          </span>
        </button>
      </td>
      <td className="px-4 py-3 tabular-nums text-ink-2">{p.phone_masked ?? "—"}</td>
      <td className="px-4 py-3">
        <Badge tone={stateTone(p.state, p.needs_human)}>{p.needs_human ? "Needs a person" : stateLabel(p.state)}</Badge>
      </td>
      <td className="px-4 py-3 text-xs text-ink-2">
        {p.next_appointment ? (
          <>
            <span className="block font-semibold text-ink">
              {istDate(p.next_appointment.starts_at)}, {istTime(p.next_appointment.starts_at)}
            </span>
            <span className="text-subtle">{doc?.name}</span>
          </>
        ) : (
          <span className="text-subtle">—</span>
        )}
      </td>
      <td className="px-4 py-3 text-right tabular-nums">{p.calls || "—"}</td>
      <td className="px-4 py-3 text-right text-xs text-subtle">{ago(p.last_activity_at)}</td>
    </tr>
  );
}

function PatientProfile({ patientId, summary, onClose }: { patientId: string; summary?: DirectoryPatient; onClose: () => void }) {
  const [booking, setBooking] = useState(false);
  const record = useQuery({ queryKey: ["console", "record", patientId], queryFn: () => jgApi.getPatientRecord(patientId) });
  const calls = useQuery({ queryKey: ["console", "patient-calls", patientId], queryFn: () => consoleApi.patientCalls(patientId) });
  const r = record.data;
  const appts = (r?.appointment_requests ?? []).slice().sort((a, b) => (a.created_at < b.created_at ? 1 : -1));

  return (
    <aside className="space-y-4" aria-label="Patient profile">
      <section className="overflow-hidden rounded-2xl border border-line bg-card">
        <div className="flex items-start gap-4 bg-brand-900 p-5 text-white">
          <Monogram name={r?.patient.full_name ?? summary?.full_name} size={56} tone="bone" />
          <div className="min-w-0 flex-1">
            <h2 className="truncate text-lg font-semibold">{r?.patient.full_name ?? summary?.full_name ?? patientId}</h2>
            <p className="text-xs text-brand-200">
              {patientId} · {LANGUAGE_LABEL[r?.patient.language ?? ""] ?? r?.patient.language ?? "—"} · {summary?.phone_masked ?? "mobile on file"}
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              <Badge tone={stateTone(r?.journey?.state ?? null, !!summary?.needs_human)}>{stateLabel(r?.journey?.state)}</Badge>
              {r?.journey?.journey_code && <Badge tone="brand">{r.journey.journey_code}</Badge>}
            </div>
          </div>
          <button type="button" onClick={onClose} aria-label="Close profile" className="rounded-lg p-1.5 text-brand-200 hover:bg-white/10">
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>
        <div className="flex flex-wrap gap-2 p-4">
          <button type="button" className={buttonClass.primary} onClick={() => setBooking(true)}>
            <CalendarPlus className="h-4 w-4" aria-hidden="true" /> Book appointment
          </button>
          {r?.journey?.journey_code && (
            <Link href={`/journey/${r.journey.journey_code}`} className={buttonClass.secondary}>
              Patient passport
            </Link>
          )}
        </div>
      </section>
      <ErrorNote error={record.error} />

      <Card title="Appointment history" subtitle="Every booking, as the hospital confirmed it" bodyClassName="p-2">
        {record.isLoading ? (
          <Skeleton className="m-3 h-24" />
        ) : appts.length === 0 ? (
          <p className="px-3 py-4 text-sm text-muted">No appointments yet.</p>
        ) : (
          <ul>
            {appts.slice(0, 6).map((a) => {
              const doc = doctorById(a.doctor_id);
              const tone: Tone = a.status === "CONFIRMED" && a.verified ? "success" : a.status === "CANCELLED" ? "neutral" : "warning";
              return (
                <li key={a.request_id} className="flex items-center gap-3 rounded-xl px-3 py-2.5">
                  {doc && <DoctorAvatar doctorId={doc.doctor_id} name={doc.name} size={34} />}
                  <div className="min-w-0 flex-1">
                    <p className="truncate text-sm font-semibold text-ink">{a.doctor_name ?? doc?.name}</p>
                    <p className="truncate text-xs text-muted">
                      {a.display_time_ist ?? istDateTime(a.created_at)} · {a.kind === "FOLLOW_UP" ? "Follow-up" : "Consultation"}
                    </p>
                  </div>
                  <Badge tone={tone}>{a.status === "CONFIRMED" && a.verified ? "Confirmed" : a.status === "CANCELLED" ? "Cancelled" : "Pending"}</Badge>
                </li>
              );
            })}
          </ul>
        )}
      </Card>

      <Card title="Calls with Vaani" subtitle="AI summaries of recent calls" action={<Sparkles className="h-4 w-4 text-action-ink" aria-hidden="true" />} bodyClassName="p-2">
        {calls.isLoading ? (
          <Skeleton className="m-3 h-20" />
        ) : (calls.data?.items ?? []).length === 0 ? (
          <p className="px-3 py-4 text-sm text-muted">This patient has not called Vaani yet.</p>
        ) : (
          <ul>
            {calls.data!.items.slice(0, 5).map((c) => (
              <li key={c.session_id}>
                <Link href={`/journeyguard/calls?call=${encodeURIComponent(c.session_id)}`} className="block rounded-xl px-3 py-2.5 hover:bg-surface-3">
                  <span className="flex items-center justify-between gap-2">
                    <span className="flex items-center gap-2 text-sm font-semibold text-ink">
                      <PhoneCall className="h-3.5 w-3.5 text-subtle" aria-hidden="true" />
                      {c.intent ?? "General enquiry"}
                    </span>
                    <span className="text-[11px] text-subtle">{istDateTime(c.started_at)}</span>
                  </span>
                  <span className="mt-1 block text-xs text-muted">
                    {c.appointment
                      ? `Booked ${c.appointment}.`
                      : c.escalation
                        ? `Escalated: ${c.escalation}.`
                        : c.handoff
                          ? "Asked for a person; the desk called back."
                          : `${c.turn_count} turns · ${c.channel}.`}
                    {c.last_caller_line ? ` Last said: “${c.last_caller_line.slice(0, 80)}”` : ""}
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        )}
      </Card>

      <div className="grid gap-4 sm:grid-cols-2 2xl:grid-cols-1">
        <Card title="Consultations" action={<Stethoscope className="h-4 w-4 text-subtle" aria-hidden="true" />}>
          {(r?.hospital_appointments ?? []).length === 0 ? (
            <p className="text-sm text-muted">No consultations on the hospital system.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {r!.hospital_appointments.slice(0, 4).map((h) => (
                <li key={h.appointment_id} className="flex justify-between gap-2">
                  <span className="truncate text-ink-2">
                    {h.doctor_name} · {h.department}
                  </span>
                  <span className="shrink-0 text-xs text-subtle">{h.status.toLowerCase()}</span>
                </li>
              ))}
            </ul>
          )}
        </Card>
        <Card title="Record references" action={<FileText className="h-4 w-4 text-subtle" aria-hidden="true" />}>
          {(r?.lab_reports ?? []).length === 0 ? (
            <p className="text-sm text-muted">No lab reports linked.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {r!.lab_reports.map((l, i) => (
                <li key={l.report_id ?? l.link_id ?? i} className="flex justify-between gap-2">
                  <span className="truncate text-ink-2">{l.test_name}</span>
                  <Badge tone={l.status === "READY" ? "success" : "warning"}>{l.status === "READY" ? "Ready" : "Pending"}</Badge>
                </li>
              ))}
            </ul>
          )}
          <p className="mt-3 text-[11px] text-subtle">References only. Results are shared by the doctor, never read out by Vaani.</p>
        </Card>
      </div>

      <BookingModal
        open={booking}
        onClose={() => setBooking(false)}
        patient={r ? { patient_id: r.patient.patient_id, full_name: r.patient.full_name, journey_id: r.journey?.journey_id ?? summary?.journey_id ?? null } : null}
      />
    </aside>
  );
}
